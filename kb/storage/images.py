"""Image acquisition, validation and context-derived descriptions.

* Only URLs whose ``host/path`` starts with an allowlisted prefix (the public Freshdesk help-center
  attachment bucket by default) are fetched; no redirects, bounded size/time, bounded retries.
* Relative/Obsidian paths are resolved only inside approved local roots (no traversal/symlink escape).
* Bytes are validated by file signature AND by decoding with Pillow (with a pixel-count bomb limit).
  SVG and every other type are rejected; nothing is executed.
* Descriptions are derived from alt text and surrounding article text, and are labelled as such:
  no visual observation is claimed and every description is flagged ``needs_review``.
"""
from __future__ import annotations

import hashlib
import io
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from PIL import Image

from kb.storage.provider import LocalStorageProvider, storage_key_for

log = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 60_000_000
MAX_SIDE = 20_000
CONNECT_TIMEOUT, READ_TIMEOUT = 10, 30
RETRIES = 3
DESCRIPTION_METHOD = "context_derived"
DESCRIPTION_VERSION = "ctx-v1"

Image.MAX_IMAGE_PIXELS = MAX_PIXELS

_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png", "PNG"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg", "JPEG"),
    (b"GIF87a", "gif", "image/gif", "GIF"),
    (b"GIF89a", "gif", "image/gif", "GIF"),
)


class ImageRejected(ValueError):
    pass


@dataclass
class StoredImage:
    sha256: str
    storage_key: str
    mime_type: str
    width: int
    height: int
    bytes: int


def sniff(data: bytes) -> tuple[str, str, str]:
    for sig, ext, mime, fmt in _SIGNATURES:
        if data.startswith(sig):
            return ext, mime, fmt
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp", "WEBP"
    head = data[:256].lstrip().lower()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or b"<svg" in head:
        raise ImageRejected("SVG is not accepted")
    raise ImageRejected("unsupported or unrecognized image type")


def validate_image(data: bytes) -> tuple[str, str, int, int]:
    if not data:
        raise ImageRejected("empty file")
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageRejected("image too large")
    ext, mime, fmt = sniff(data)
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != fmt:
                raise ImageRejected(f"signature/decoder mismatch ({im.format} vs {fmt})")
            width, height = im.size
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()  # full decode catches truncated files verify() can miss
    except ImageRejected:
        raise
    except Image.DecompressionBombError:
        raise ImageRejected("decompression bomb limit exceeded") from None
    except Exception as exc:
        raise ImageRejected(f"cannot decode image ({exc.__class__.__name__})") from None
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
        raise ImageRejected("invalid image dimensions")
    return ext, mime, width, height


_KEY_LOCKS: dict[str, threading.Lock] = {}
_KEY_LOCKS_GUARD = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _KEY_LOCKS_GUARD:
        return _KEY_LOCKS.setdefault(key, threading.Lock())


def store_bytes(provider: LocalStorageProvider, data: bytes) -> StoredImage:
    ext, mime, width, height = validate_image(data)
    sha = hashlib.sha256(data).hexdigest()
    key = storage_key_for(sha, ext)
    # Identical bytes from different URLs map to one key: serialize writers of the same key
    # (on Windows os.replace fails while another thread has the target open).
    with _lock_for(key):
        if not provider.verify(key, sha):
            try:
                provider.write(key, data)
            except PermissionError:
                if not provider.verify(key, sha):  # another process wrote the same content
                    raise
            if not provider.verify(key, sha):
                raise ImageRejected("stored file failed checksum verification")
    return StoredImage(sha, key, mime, width, height, len(data))


def is_allowed_url(url: str, allowlist: tuple[str, ...]) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return False
    if parts.port not in (None, 443):
        return False
    hostpath = f"{parts.hostname.lower()}{parts.path}"
    if ".." in PurePosixPath(unquote(parts.path)).parts:
        return False
    return any(prefix and hostpath.startswith(prefix.strip()) for prefix in allowlist)


def original_filename(url: str) -> str | None:
    name = PurePosixPath(unquote(urlsplit(url).path)).name
    return name[:255] or None


def fetch_url(url: str, allowlist: tuple[str, ...], session=None) -> bytes:
    """Download an allowlisted public asset. Raises ImageRejected or RuntimeError."""
    import requests

    if not is_allowed_url(url, allowlist):
        raise ImageRejected("host/path not in the fetch allowlist")
    sess = session or requests.Session()
    last_err = "unknown"
    for attempt in range(1, RETRIES + 1):
        try:
            with sess.get(url, stream=True, allow_redirects=False,
                          timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                          headers={"User-Agent": "intoaec-kb-image-sync/1.0"}) as resp:
                if 300 <= resp.status_code < 400:
                    raise ImageRejected(f"redirects are not followed (HTTP {resp.status_code})")
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_err = f"HTTP {resp.status_code}"
                    raise RuntimeError(last_err)
                if resp.status_code != 200:
                    raise ImageRejected(f"HTTP {resp.status_code}")
                declared = resp.headers.get("Content-Length")
                if declared and declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                    raise ImageRejected("declared size too large")
                buf = bytearray()
                for block in resp.iter_content(65536):
                    buf.extend(block)
                    if len(buf) > MAX_IMAGE_BYTES:
                        raise ImageRejected("download exceeded size limit")
                return bytes(buf)
        except ImageRejected:
            raise
        except Exception as exc:  # network errors / retryable statuses
            last_err = str(exc).splitlines()[0][:200] if str(exc) else exc.__class__.__name__
            if attempt < RETRIES:
                time.sleep(0.5 * 2 ** attempt)
    raise RuntimeError(f"fetch failed after {RETRIES} attempts: {last_err}")


def resolve_local(target: str, base_dir: Path, approved_roots: list[Path]) -> Path:
    """Resolve a relative/Obsidian image path strictly inside approved roots."""
    if "\x00" in target or target.startswith(("/", "\\")) or ":" in target:
        raise ImageRejected("absolute or unsafe local path")
    candidate = (base_dir / unquote(target)).resolve()
    for root in approved_roots:
        root = root.resolve()
        if root in candidate.parents and candidate.is_file():
            return candidate
    raise ImageRejected("local image not found inside approved roots")


def describe(title: str, heading_path: list[str], alt_text: str | None, before: str, after: str) -> tuple[str, bool]:
    """Context-derived description. Returns (description, needs_review)."""
    section = " > ".join(p for p in heading_path if p and p.strip().lower() != title.strip().lower())
    parts = [f'Screenshot in IntoAEC help article "{title}"']
    if section:
        parts[0] += f', section "{section}"'
    parts[0] += "."
    if alt_text:
        parts.append(f"Alt text: {alt_text}.")
    ctx = []
    if before:
        ctx.append(f'preceding text: "{before[-160:].strip()}"')
    if after:
        ctx.append(f'following text: "{after[:160].strip()}"')
    if ctx:
        parts.append("Context — " + "; ".join(ctx) + ".")
    parts.append("Description derived from article context only; image content not visually verified.")
    return " ".join(parts), True
