"""Draft -> preview -> publish for manually uploaded articles.

A draft lives in ``storage/uploads/<id>/`` (gitignored) and expires after a day. Publishing writes one
Markdown file plus its images into ``content/help-articles`` (the source of truth, like a scraped
article) and runs the normal ``ingest()`` for that file. If indexing fails, the files are taken out
again, so an article is either fully published or not there at all.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import shutil
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

from kb.config import Settings
from kb.content.inventory import Inventory, SourceFile, scan
from kb.sync.freshdesk import MANUAL_ID_PREFIX, MANUAL_SOURCE, TITLE_NAME_MAX, atomic_write, safe_name
from kb.uploads.document import ExtractionError, escape
from kb.uploads.extract import run_isolated

log = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
DRAFT_TTL_S = 24 * 3600
TITLE_MIN, TITLE_MAX = 3, 200
FOLDER_NAME_MIN, FOLDER_NAME_MAX = 2, 80
KINDS = {".pdf": "pdf", ".docx": "docx", ".csv": "csv", ".xlsx": "xlsx", ".xlsm": "xlsx"}
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old Office formats and password-protected files
SIMILAR_WARNING = 0.6  # share of identical four-word sequences
DRAFT_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MANUAL_ID_RE = re.compile(rf"^{MANUAL_ID_PREFIX}[0-9a-f]{{12}}$")
# "images" holds the pictures of uploads; the others are reserved by Windows.
RESERVED_FOLDER_RE = re.compile(r"^(images|con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)
IMAGE_NAME_RE = re.compile(r"^img-\d{3}\.(png|jpg|gif|webp)$")

# (inventory with the one new article) -> {"status", "errors"}
IndexFn = Callable[[Inventory], dict]


class UploadError(Exception):
    """Message is safe to show to users."""

    def __init__(self, status: int, code: str, message: str, article: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.article = status, code, article


# ------------------------------------------------------------------------------------ validation
def check_file(filename: str, data: bytes) -> tuple[str, str]:
    """(clean file name, kind) after checking the extension, size and actual content."""
    name = re.sub(r"[\x00-\x1f]", "", unicodedata.normalize("NFC", filename)).replace("\\", "/").rsplit("/", 1)[-1].strip()[-200:]
    kind = KINDS.get(Path(name).suffix.lower())
    if not kind:
        raise UploadError(415, "UNSUPPORTED_TYPE", "Only PDF, DOCX, CSV and Excel (.xlsx) files can be uploaded.")
    if not data:
        raise UploadError(400, "EMPTY_FILE", "The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError(413, "TOO_LARGE", f"The file is larger than {MAX_UPLOAD_BYTES // 1048576} MB.")
    if kind in ("docx", "xlsx") and data.startswith(OLE_SIGNATURE):
        raise UploadError(422, "ENCRYPTED", f"This file is password protected or in the old .{kind[:3]} format. "
                                            f"Save it as a normal .{kind} file and upload it again.")
    if kind == "csv":  # plain text has no signature
        valid = not data.startswith((b"PK\x03\x04", b"%PDF-", OLE_SIGNATURE)) and (
            data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\0" not in data[:65536])
    else:
        valid = b"%PDF-" in data[:1024] if kind == "pdf" else data.startswith(b"PK\x03\x04")
    if not valid:
        raise UploadError(415, "UNSUPPORTED_TYPE", f"This file is not a valid {kind.upper()} document.")
    return name, kind


def clean_title(title: object) -> str:
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", title).split()) if isinstance(title, str) else ""
    if not TITLE_MIN <= len(text) <= TITLE_MAX or not re.search(r"\w", text):
        raise UploadError(400, "INVALID_TITLE", f"Enter a title of {TITLE_MIN} to {TITLE_MAX} characters.")
    return text


def resolve_folder(root: Path, parts: object, min_depth: int = 2) -> Path:
    """An existing ``group/folder[/subfolder]`` below the content root. Never creates folders."""
    error = UploadError(400, "INVALID_FOLDER", "Choose an existing folder for the article.")
    if not isinstance(parts, list) or not min_depth <= len(parts) <= 8:
        raise error
    root = root.resolve()
    folder = root
    for p in parts:
        if not isinstance(p, str) or not p or p.startswith(".") or re.search(r'[\\/:\x00-\x1f]', p):
            raise error
        folder = folder / p
        if folder.is_symlink() or not folder.is_dir():
            raise error
    if root not in folder.resolve().parents:
        raise error
    return folder


def new_folder(root: Path, parts: object) -> Path:
    """Path for a new ``group/folder`` in an existing group. Publishing creates it."""
    if not isinstance(parts, list) or len(parts) != 2:
        raise UploadError(400, "INVALID_FOLDER", "Choose where to create the new folder.")
    group = resolve_folder(root, parts[:1], min_depth=1)
    raw = parts[1] if isinstance(parts[1], str) else ""
    name = safe_name(re.sub(r"[\x00-\x1f\x7f]", " ", raw), FOLDER_NAME_MAX + 1)
    if not FOLDER_NAME_MIN <= len(name) <= FOLDER_NAME_MAX or not title_key(raw) or name.startswith(".") \
            or RESERVED_FOLDER_RE.match(name):
        raise UploadError(400, "INVALID_FOLDER_NAME", "This folder name cannot be used. Choose another name.")
    for d in group.iterdir():
        if d.is_dir() and title_key(d.name) == title_key(name):
            raise UploadError(409, "FOLDER_EXISTS", f"The folder “{d.name}” already exists. Choose it from the list.")
    return group / name


# ------------------------------------------------------------------------------------ duplicates
def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _body_words(sf_title: str, plain_text: str) -> list[str]:
    words, title = _words(plain_text), _words(sf_title)
    return words[len(title):] if title and words[: len(title)] == title else words


def _shingles(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + 4]) for i in range(max(1, len(words) - 3))}


def title_key(title: str) -> str:
    return " ".join(_words(title))


def _ref(sf: SourceFile) -> dict:
    return {"id": sf.article_id, "title": sf.title, "category": sf.category}


def find_duplicates(inv: Inventory, article_id: str, file_sha256: str, title: str, plain_text: str) -> list[dict]:
    """Raise when the file or its text is already an article; return articles that are merely similar."""
    mine = _body_words(title, plain_text)
    shingles = _shingles(mine)
    similar = []
    for sf in inv.files:
        if sf.article_id == article_id:
            continue
        if sf.parsed.frontmatter.get("source_sha256") == file_sha256:
            raise UploadError(409, "DUPLICATE_FILE", f"This file was already uploaded as “{sf.title}”.", _ref(sf))
        other = _body_words(sf.title, sf.parsed.plain_text)
        if mine and mine == other:
            raise UploadError(409, "DUPLICATE_CONTENT", f"An article with the same content already exists: “{sf.title}”.",
                              _ref(sf))
        theirs = _shingles(other)
        score = len(shingles & theirs) / max(1, len(shingles | theirs))
        if score >= SIMILAR_WARNING:
            similar.append({**_ref(sf), "score": round(score, 2)})
    return sorted(similar, key=lambda s: -s["score"])[:3]


# --------------------------------------------------------------------------------------- manager
class UploadManager:
    def __init__(self, settings: Settings, index: IndexFn | None, content_lock: threading.Lock | None = None,
                 deactivate: Callable[[str], None] | None = None):
        self.root = settings.content_root
        self.ocr_env = {"KB_OCR_ENGINE": settings.ocr_engine, "KB_OCR_LANG": settings.ocr_language}
        self.drafts = settings.image_storage_root.parent / "uploads"
        self.archive = settings.sync_archive_root
        self.index = index  # None = search/indexing is not available
        self.deactivate = deactivate
        self.content_lock = content_lock or threading.Lock()  # shared with the Freshdesk sync
        self.extracting = threading.Lock()  # one document at a time keeps memory bounded
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}

    # ------------------------------------------------------------------------------- drafts
    def _dir(self, draft_id: str) -> Path:
        if not DRAFT_ID_RE.match(draft_id) or not (self.drafts / draft_id / "draft.json").is_file():
            raise UploadError(404, "NOT_FOUND", "This upload no longer exists. Upload the file again.")
        return self.drafts / draft_id

    def _load(self, draft_id: str) -> dict:
        for attempt in range(20):
            try:
                return json.loads((self._dir(draft_id) / "draft.json").read_text(encoding="utf-8"))
            except PermissionError:  # Windows: the file is being replaced, or OneDrive / antivirus holds it
                if attempt == 19:
                    raise
                time.sleep(0.05)

    def _save(self, draft: dict) -> None:
        atomic_write(self.drafts / draft["id"] / "draft.json", json.dumps(draft, ensure_ascii=False))

    def _cleanup(self) -> None:
        if not self.drafts.is_dir():
            return
        for d in self.drafts.iterdir():
            with self.lock:
                busy = self.jobs.get(d.name, {}).get("status") == "publishing"
            if not busy and DRAFT_ID_RE.match(d.name) and time.time() - d.stat().st_mtime > DRAFT_TTL_S:
                shutil.rmtree(d, ignore_errors=True)
                with self.lock:
                    self.jobs.pop(d.name, None)

    def create(self, filename: str, data: bytes) -> dict:
        name, kind = check_file(filename, data)
        sha = hashlib.sha256(data).hexdigest()
        inv = scan(self.root)
        # Cheap check first: the very same file needs no extraction.
        for sf in inv.files:
            if sf.parsed.frontmatter.get("source_sha256") == sha:
                raise UploadError(409, "DUPLICATE_FILE", f"This file was already uploaded as “{sf.title}”.", _ref(sf))
        self._cleanup()
        draft_id, article_id = secrets.token_hex(16), MANUAL_ID_PREFIX + secrets.token_hex(6)
        folder = self.drafts / draft_id
        folder.mkdir(parents=True)
        try:
            source = folder / f"source.{kind}"
            source.write_bytes(data)
            with self.extracting:
                found = run_isolated(source, kind, folder, f"images/{article_id}", env=self.ocr_env)
            source.unlink(missing_ok=True)
            title = found["title"] or " ".join(re.sub(r"[_]+", " ", Path(name).stem).split())
            draft = {"id": draft_id, "articleId": article_id, "fileName": name, "kind": kind, "size": len(data),
                     "sha256": sha, "title": title[:TITLE_MAX], "markdown": found["markdown"], "images": found["images"],
                     "warnings": found["warnings"], "stats": found["stats"], "published": None}
            draft["similar"] = find_duplicates(inv, article_id, sha, title, self._parse(draft, title).plain_text)
            self._save(draft)
        except ExtractionError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise UploadError(422, exc.code, str(exc)) from None
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self.status(draft_id)

    def status(self, draft_id: str) -> dict:
        draft = self._load(draft_id)
        with self.lock:
            job = dict(self.jobs.get(draft_id) or {})
        out = {k: draft[k] for k in ("id", "articleId", "fileName", "kind", "size", "title", "markdown", "images",
                                     "warnings", "stats", "similar", "published")}
        out["status"] = "published" if draft["published"] else job.get("status", "ready")
        out["message"] = job.get("message")
        out["error"] = job.get("error")
        return out

    def image(self, draft_id: str, name: str) -> bytes:
        folder = self._dir(draft_id)
        if not IMAGE_NAME_RE.match(name) or not (folder / "images" / name).is_file():
            raise UploadError(404, "NOT_FOUND", "Not found")
        return (folder / "images" / name).read_bytes()

    def discard(self, draft_id: str) -> None:
        folder = self._dir(draft_id)
        with self.lock:
            if self.jobs.get(draft_id, {}).get("status") == "publishing":
                raise UploadError(409, "BUSY", "This article is being published.")
            self.jobs.pop(draft_id, None)
        shutil.rmtree(folder, ignore_errors=True)

    # ------------------------------------------------------------------------------ publish
    def publish(self, draft_id: str, title: object, folder: object, category: object = None,
                parent_category: object = None, create_folder: bool = False) -> dict:
        draft = self._load(draft_id)
        if draft["published"]:
            raise UploadError(409, "ALREADY_PUBLISHED", "This upload is already published.", draft["published"])
        if self.index is None:
            raise UploadError(503, "INDEX_UNAVAILABLE", "The search index is not available, so nothing was published.")
        title = clean_title(title)
        dest = new_folder(self.root, folder) if create_folder else resolve_folder(self.root, folder)
        names = [c.strip() if isinstance(c, str) and 0 < len(c.strip()) <= 200 else d
                 for c, d in ((category, folder[-1]), (parent_category, folder[0]))]
        with self.lock:
            if self.jobs.get(draft_id, {}).get("status") == "publishing":
                raise UploadError(409, "BUSY", "This article is already being published.")
            self.jobs[draft_id] = {"status": "publishing", "message": "Waiting to start", "error": None}
        threading.Thread(target=self._run, args=(draft, title, dest, *names), name="kb-upload", daemon=True).start()
        return self.status(draft_id)

    def _set(self, draft_id: str, **kw) -> None:
        with self.lock:
            self.jobs[draft_id] = {**self.jobs.get(draft_id, {}), **kw}

    def _run(self, draft: dict, title: str, dest: Path, category: str, parent: str) -> None:
        try:
            if self.content_lock.locked():
                self._set(draft["id"], message="Waiting for another update to finish")
            with self.content_lock:
                self._publish(draft, title, dest, category, parent)
            self._set(draft["id"], status="published", message="Published")
        except UploadError as exc:
            self._set(draft["id"], status="failed", message=None,
                      error={"code": exc.code, "message": str(exc), "article": exc.article})
        except Exception as exc:  # never let a job crash the service
            log.error("upload publish failed: %s", type(exc).__name__)
            self._set(draft["id"], status="failed", message=None,
                      error={"code": "PUBLISH_FAILED", "message": "The article could not be published. Nothing was changed; "
                                                                  "try again.", "article": None})

    @staticmethod
    def _render(draft: dict, title: str, category: str, parent: str) -> str:
        fm = {"article_id": draft["articleId"], "category": category, "parent_category": parent, "title": title,
              "source": MANUAL_SOURCE, "source_file": draft["fileName"], "source_sha256": draft["sha256"],
              "uploaded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        head = yaml.safe_dump(fm, sort_keys=True, allow_unicode=True, width=10_000)
        return f"---\n{head}---\n\n# {escape(title)}\n\n{draft['markdown']}\n"

    def _parse(self, draft: dict, title: str):
        from kb.content.parser import parse_article

        return parse_article(self._render(draft, title, "-", "-"))

    def _publish(self, draft: dict, title: str, dest: Path, category: str, parent: str) -> None:
        aid = draft["articleId"]
        self._set(draft["id"], message="Checking for duplicates")
        inv = scan(self.root)
        find_duplicates(inv, aid, draft["sha256"], title, self._parse(draft, title).plain_text)
        rel_dir = dest.relative_to(self.root).as_posix()
        for sf in inv.files:
            if sf.article_id != aid and sf.rel_path.rsplit("/", 1)[0] == rel_dir and title_key(sf.title) == title_key(title):
                raise UploadError(409, "DUPLICATE_TITLE", f"“{sf.title}” already exists in this folder. "
                                                          "Choose another title or folder.", _ref(sf))
        self._remove(inv, aid)  # left over from an attempt that was interrupted

        self._set(draft["id"], message="Saving the article")
        target = dest / f"{safe_name(title, TITLE_NAME_MAX)}-{aid}.md"
        images = dest / "images" / aid
        created = not dest.exists()
        try:
            dest.mkdir(exist_ok=True)
            if draft["images"]:
                shutil.copytree(self.drafts / draft["id"] / "images", images)
            atomic_write(target, self._render(draft, title, category, parent))
            mine = [sf for sf in scan(self.root).files if sf.article_id == aid]
            if not mine:
                raise RuntimeError("written article was not picked up by the content scan")
            self._set(draft["id"], message="Updating the search index")
            result = self.index(Inventory(self.root, mine, [], [], []))
            if result.get("status") != "succeeded":
                log.error("indexing an upload ended as %s", result.get("status"))
                raise UploadError(502, "INDEX_FAILED", "The search index could not be updated, so the article was not "
                                                       "published. Try again.")
        except BaseException:
            target.unlink(missing_ok=True)
            self._drop_images(images)
            if created:
                self._rmdir(dest)
            if self.deactivate:
                try:
                    self.deactivate(aid)
                except Exception as exc:
                    log.error("could not deactivate a failed upload: %s", type(exc).__name__)
            raise
        draft["published"] = {"id": aid, "title": title, "category": category}
        self._save(draft)

    def _remove(self, inv: Inventory, aid: str) -> None:
        for sf in inv.files:
            if sf.article_id == aid:
                path = self.root / sf.rel_path
                path.unlink(missing_ok=True)
                self._drop_images(path.parent / "images" / aid)

    @staticmethod
    def _rmdir(folder: Path) -> None:
        try:
            folder.rmdir()  # only succeeds when empty
        except OSError:
            pass

    def _drop_images(self, folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)
        self._rmdir(folder.parent)

    # ------------------------------------------------------------------------------- delete
    def delete_article(self, article_id: str) -> dict:
        """Take a published upload out of the content and the index. Its files move to the sync archive."""
        if not MANUAL_ID_RE.match(article_id):
            raise UploadError(403, "NOT_AN_UPLOAD", "Only uploaded articles can be deleted here.")
        if not self.content_lock.acquire(timeout=5):
            raise UploadError(409, "BUSY", "Another update is running. Try again when it has finished.")
        try:
            sf = next((f for f in scan(self.root).files if f.article_id == article_id), None)
            if sf is None:
                raise UploadError(404, "NOT_FOUND", "This article does not exist or was already deleted.")
            path = self.root / sf.rel_path
            images = path.parent / "images" / article_id
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            kept = self.archive / f"{stamp}-{article_id}" / "removed" / Path(sf.rel_path).parent
            moved: list[tuple[Path, Path]] = []
            try:
                for src, dst in ((path, kept / path.name), (images, kept / "images" / article_id)):
                    if src.exists():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(src, dst)
                        moved.append((src, dst))
                if self.deactivate:
                    self.deactivate(article_id)
            except Exception as exc:
                log.error("deleting an upload failed: %s", type(exc).__name__)
                for src, dst in reversed(moved):
                    shutil.move(dst, src)
                raise UploadError(502, "DELETE_FAILED", "The article could not be deleted. Nothing was changed; try again.") from None
            self._rmdir(images.parent)
            self._rmdir(path.parent)
            return {"ok": True, **_ref(sf)}
        finally:
            self.content_lock.release()
