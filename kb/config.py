"""Runtime configuration for the IntoAEC knowledge base.

Values come from real environment variables first, then from the gitignored
``.env.kb`` file in the project root. Nothing here prints secrets: use
:func:`redact_dsn` whenever a connection string must appear in a log line.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# Keep transformers from importing TensorFlow/Flax (slow, noisy, not used).
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env.kb"

_PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")


def _load_env_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE reader (no interpolation, no code execution)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def redact_dsn(dsn: str | None) -> str:
    """Return a DSN with the password replaced, safe for logs."""
    if not dsn:
        return "<unset>"
    try:
        parts = urlsplit(dsn)
        netloc = parts.hostname or ""
        if parts.port:
            netloc += f":{parts.port}"
        if parts.username:
            netloc = f"{parts.username}:***@{netloc}"
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except Exception:  # pragma: no cover - defensive
        return "<unparseable dsn>"


def dsn_with_database(dsn: str, database: str) -> str:
    """Same server/credentials, different database name."""
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", database):
        raise ValueError("invalid database name")
    parts = urlsplit(dsn)
    return urlunsplit((parts.scheme, parts.netloc, "/" + database, parts.query, ""))


def validate_profile_id(profile_id: str) -> str:
    if not isinstance(profile_id, str) or not _PROFILE_ID_RE.fullmatch(profile_id):
        raise ValueError(f"invalid profile id: {profile_id!r}")
    return profile_id


@dataclass(frozen=True, kw_only=True)
class Settings:
    # repr=False: connection strings (with passwords) must never appear in tracebacks or logs
    database_url: str | None = field(repr=False)
    admin_database_url: str | None = field(repr=False)
    test_database_url: str | None = field(repr=False)
    content_root: Path
    image_storage_root: Path
    image_base_url: str
    embedding_device: str
    embedding_batch_size: int
    active_profile: str | None
    log_level: str
    results_dir: Path
    benchmarks_dir: Path
    image_fetch_allowlist: tuple[str, ...] = field(default_factory=tuple)
    # Loopback search/sync service used by the Next.js site. The token is a shared secret.
    service_token: str | None = field(default=None, repr=False)
    service_port: int = 8765
    freshdesk_portal: str = "https://intoaecorg.freshdesk.com"
    sync_archive_root: Path | None = None
    # OCR for scanned PDF uploads (kb/uploads/ocr.py): auto, windows, tesseract or off
    ocr_engine: str = "auto"
    ocr_language: str = ""

    @property
    def db_name(self) -> str | None:
        if not self.database_url:
            return None
        return urlsplit(self.database_url).path.lstrip("/") or None


def _resolve_dir(value: str | None, default: str) -> Path:
    p = Path(value) if value else Path(default)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return p.resolve()


def load_settings(env_file: Path | None = ENV_FILE) -> Settings:
    file_values = _load_env_file(env_file) if env_file else {}

    def get(key: str, default: str | None = None) -> str | None:
        v = os.environ.get(key)
        if v is None or v == "":
            v = file_values.get(key)
        if v is None or v == "" or "<password>" in v:
            return default
        return v

    database_url = get("DATABASE_URL")
    test_url = get("TEST_DATABASE_URL")
    if not test_url and database_url:
        test_url = dsn_with_database(database_url, "intoaec_kb_test")

    return Settings(
        database_url=database_url,
        admin_database_url=get("KB_ADMIN_DATABASE_URL"),
        test_database_url=test_url,
        # VAULT_PATH kept as an alias; the approved corpus is content/help-articles.
        content_root=_resolve_dir(get("KB_CONTENT_ROOT") or get("VAULT_PATH"), "content/help-articles"),
        image_storage_root=_resolve_dir(get("IMAGE_STORAGE_ROOT"), "storage/images"),
        image_base_url=(get("IMAGE_BASE_URL", "http://127.0.0.1:8000/images") or "").rstrip("/"),
        embedding_device=get("EMBEDDING_DEVICE", "cpu") or "cpu",
        embedding_batch_size=int(get("EMBEDDING_BATCH_SIZE", "32") or 32),
        active_profile=get("ACTIVE_PROFILE"),
        log_level=(get("LOG_LEVEL", "INFO") or "INFO").upper(),
        results_dir=_resolve_dir(get("KB_RESULTS_DIR"), "results"),
        benchmarks_dir=_resolve_dir(get("KB_BENCHMARKS_DIR"), "benchmarks"),
        image_fetch_allowlist=tuple(
            (get("IMAGE_FETCH_ALLOWLIST") or
             "s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/").split(",")
        ),
        service_token=get("KB_SERVICE_TOKEN"),
        service_port=int(get("KB_SERVICE_PORT", "8765") or 8765),
        freshdesk_portal=get("KB_FRESHDESK_PORTAL", "https://intoaecorg.freshdesk.com") or "https://intoaecorg.freshdesk.com",
        sync_archive_root=_resolve_dir(get("KB_SYNC_ARCHIVE_ROOT"), "storage/sync-archive"),
        ocr_engine=(get("KB_OCR_ENGINE", "auto") or "auto").lower(),
        ocr_language=get("KB_OCR_LANG", "") or "",
    )


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "urllib3", "huggingface_hub", "sentence_transformers", "filelock"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
