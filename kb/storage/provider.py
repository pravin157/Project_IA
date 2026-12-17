"""Storage abstraction for image bytes. Local filesystem now; S3 later by swapping the provider.

Logical storage keys look like ``images/ab/<sha256>.png``. Article/image identifiers never
contain a provider-specific path, so a later S3 migration changes configuration and URL
mapping only.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Protocol

KEY_RE = re.compile(r"^images/[0-9a-f]{2}/[0-9a-f]{64}\.(png|jpg|gif|webp)$")


class StorageError(ValueError):
    pass


def storage_key_for(sha256: str, ext: str) -> str:
    key = f"images/{sha256[:2]}/{sha256}.{ext}"
    if not KEY_RE.fullmatch(key):
        raise StorageError("invalid storage key")
    return key


class StorageProvider(Protocol):
    def exists(self, key: str) -> bool: ...
    def read(self, key: str) -> bytes: ...
    def write(self, key: str, data: bytes) -> None: ...
    def resolve(self, key: str) -> Path | str: ...
    def url(self, key: str) -> str | None: ...


class LocalStorageProvider:
    """Files under ``root`` (the folder that *contains* the per-hash subfolders).

    ``root`` = storage/images and key = images/ab/<sha>.png -> storage/images/ab/<sha>.png.
    """

    def __init__(self, root: Path, base_url: str | None = None, url_enabled: bool = False):
        self.root = Path(root).resolve()
        self.base_url = (base_url or "").rstrip("/")
        self.url_enabled = url_enabled

    def _path(self, key: str) -> Path:
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            raise StorageError("invalid storage key")
        p = (self.root / key[len("images/"):]).resolve()
        if self.root not in p.parents:
            raise StorageError("path escapes storage root")
        return p

    def resolve(self, key: str) -> Path:
        return self._path(key)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def verify(self, key: str, sha256: str) -> bool:
        p = self._path(key)
        if not p.is_file():
            return False
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest() == sha256

    def write(self, key: str, data: bytes) -> None:
        """Atomic write: temp file in the same folder, fsync, then os.replace."""
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=p.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            for attempt in range(5):  # OneDrive/antivirus can hold the target briefly on Windows
                try:
                    os.replace(tmp, p)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.2 * (attempt + 1))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def url(self, key: str) -> str | None:
        """HTTP URL served by `python -m kb.cli serve` (127.0.0.1 only). None when disabled."""
        self._path(key)
        if not self.url_enabled or not self.base_url:
            return None
        return f"{self.base_url}/{key[len('images/'):]}"
