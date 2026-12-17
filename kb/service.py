"""Loopback HTTP service used by the Next.js site: semantic search, screenshots and Freshdesk sync.

    python -m kb.cli serve-api            # http://127.0.0.1:8765

Every request must carry ``X-KB-Token: <KB_SERVICE_TOKEN>`` (shared secret, set in .env.kb and in the
site's .env.local). The service binds to loopback only, never logs queries, never returns local paths,
and keeps the embedding model warm so a search takes tens of milliseconds.

Endpoints
    GET  /health                    model / profile / sync state
    POST /search   {"query", "top_k"?, "category"?}
    GET  /images/<ab>/<sha256>.<ext>
    GET  /sync                      current or last sync job
    POST /sync     {"dry_run"?: bool}   start a sync job (409 if one is running)
"""
from __future__ import annotations

import hmac
import json
import logging
import re
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from kb.config import Settings

log = logging.getLogger(__name__)

MAX_BODY = 4096
MAX_QUERY = 200
MAX_TOP_K = 20
# Locked production configuration (benchmarks/locked_config.json): HNSW with ef_search = 40.
ANN = True
EF_SEARCH = 40
_IMG_RE = re.compile(r"^/images/([0-9a-f]{2}/[0-9a-f]{64}\.(png|jpg|gif|webp))$")
_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------------------------------ search
def clean_snippet(text: str, heading: str) -> str:
    """Readable passage for result lists: no image markers, Markdown bullets/emphasis or repeated heading."""
    s = re.sub(r"\[image\]|https?://\S+", " ", text)
    s = re.sub(r"(^|\s)[*+-]\s+", " ", s)
    s = s.replace("**", "").replace("__", "")
    s = " ".join(s.split())
    if heading and s.lower().startswith(heading.lower()):
        s = s[len(heading):].lstrip(" :-–—")
    return s


class SearchEngine:
    """One DB connection + one warm model, serialised by a lock (a search takes ~30 ms)."""

    def __init__(self, settings: Settings):
        from kb.db.connection import connect
        from kb.db.repo import active_profile
        from kb.embeddings.base import parse_profile_id
        from kb.evaluation.experiments import embedder_factory
        from kb.retrieval.search import Searcher
        from kb.storage.provider import LocalStorageProvider

        self.settings = settings
        self.lock = threading.Lock()
        self.conn = connect(settings.database_url, autocommit=True)
        self.profile_id = settings.active_profile or active_profile(self.conn)
        if not self.profile_id:
            raise SystemExit("no active profile: run `python -m kb.cli activate-profile --profile <id>` first")
        self.model_key = parse_profile_id(self.profile_id).model_key
        self.provider = LocalStorageProvider(settings.image_storage_root)
        factory = embedder_factory(settings)
        self.embedder = factory(self.model_key)
        self.embedder.embed_query("warm up")
        self.searcher = Searcher(self.conn, embedder_factory=lambda key: self.embedder_for(key, factory),
                                 provider=self.provider)

    def embedder_for(self, key, factory):
        return self.embedder if key == self.model_key else factory(key)

    def search(self, query: str, top_k: int, category: str | None) -> dict:
        from kb.retrieval.search import SearchError

        t0 = time.perf_counter()
        with self.lock:
            try:
                res = self.searcher.search(query, top_k=top_k, profile_id=self.profile_id, mode="vector",
                                           categories=[category] if category else None, level="article",
                                           ann=ANN, ef_search=EF_SEARCH, with_images=True)
            except SearchError as exc:
                raise ServiceError(400, str(exc)) from None
        out = []
        for h in res.hits:
            ev = clean_snippet(h.evidence, h.heading_path[-1] if h.heading_path else "")
            out.append({
                "articleId": h.article_id, "title": h.title, "category": h.category, "section": h.heading_path,
                "snippet": ev[:420] + ("…" if len(ev) > 420 else ""), "score": round(float(h.score), 4),
                "images": [{"key": im.storage_key, "width": im.width, "height": im.height,
                            "description": im.description}
                           for im in h.images if im.storage_key and im.file_exists][:4],
            })
        return {"query": res.query, "profile": self.profile_id, "tookMs": round((time.perf_counter() - t0) * 1000, 1),
                "results": out}

    def reconnect(self):
        from kb.db.connection import connect
        from kb.retrieval.search import Searcher

        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = connect(self.settings.database_url, autocommit=True)
            self.searcher = Searcher(self.conn, embedder_factory=self.searcher.embedder_factory, provider=self.provider)


# -------------------------------------------------------------------------------------------- sync
class SyncJobs:
    """At most one sync at a time. State is kept in memory and the last result in storage/sync/."""

    def __init__(self, settings: Settings, engine: SearchEngine | None):
        self.settings = settings
        self.engine = engine
        self.lock = threading.Lock()
        self.state_file = settings.image_storage_root.parent / "sync" / "last_sync.json"
        self.state: dict = {"running": False, "job": None, "last": self._load_last()}

    def _load_last(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def status(self) -> dict:
        with self.lock:
            return json.loads(json.dumps(self.state))

    def _update(self, **kw):
        with self.lock:
            if self.state["job"] is not None:
                self.state["job"].update(kw)

    def start(self, dry_run: bool) -> tuple[bool, dict]:
        with self.lock:
            if self.state["running"]:
                return False, json.loads(json.dumps(self.state))
            self.state["running"] = True
            self.state["job"] = {"id": time.strftime("%Y%m%d-%H%M%S"), "dryRun": dry_run, "phase": "starting",
                                 "message": "Starting", "done": 0, "total": 0, "startedAt": time.time()}
        threading.Thread(target=self._run, args=(dry_run,), name="kb-sync", daemon=True).start()
        return True, self.status()

    def _run(self, dry_run: bool):
        from kb.sync.freshdesk import sync

        summary: dict = {}
        try:
            res = sync(self.settings.content_root, self.settings.sync_archive_root, self.settings.freshdesk_portal,
                       dry_run=dry_run, progress=lambda **kw: self._update(**kw))
            changed = sum(res.counts.get(k, 0) for k in ("added", "updated", "moved", "archived"))
            summary = {"status": res.status, "counts": res.counts, "remoteArticles": res.remote_articles,
                       "completeCrawl": res.complete_crawl, "errors": res.errors[:20],
                       "changes": [{"kind": c.kind, "articleId": c.article_id, "title": c.title}
                                   for c in res.changes][:200],
                       "archivedTo": res.archived_dir}
            if res.status in ("completed", "completed_with_errors") and changed:
                self._update(phase="indexing", message=f"Updating the search index for {changed} change(s)")
                summary["index"] = self._reindex(deactivate_missing=res.counts.get("archived", 0) > 0)
                if summary["index"].get("status") == "failed":
                    summary["status"] = "completed_with_errors"
            elif res.status in ("completed", "completed_with_errors"):
                summary["index"] = {"status": "skipped", "reason": "no changes"}
        except Exception as exc:  # never let a job crash the service
            log.error("sync job failed: %s", type(exc).__name__)
            log.debug("%s", traceback.format_exc())
            summary = {"status": "failed", "errors": [f"internal error ({type(exc).__name__})"]}
        with self.lock:
            job = self.state["job"] or {}
            last = {**summary, "id": job.get("id"), "dryRun": dry_run, "startedAt": job.get("startedAt"),
                    "finishedAt": time.time()}
            self.state.update(running=False, job=None, last=last)
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(last, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.warning("could not persist the sync result")

    def _reindex(self, deactivate_missing: bool) -> dict:
        from kb.db.connection import connect
        from kb.embeddings.base import parse_profile_id
        from kb.evaluation.experiments import embedder_factory, parse_config_id
        from kb.ingestion.pipeline import ingest

        profile = self.engine.profile_id if self.engine else self.settings.active_profile
        if not profile:
            return {"status": "failed", "errors": ["no active profile"]}
        cfg = parse_config_id(parse_profile_id(profile).chunking_config_id)
        factory = embedder_factory(self.settings)
        ef = (lambda key: self.engine.embedder_for(key, factory)) if self.engine else factory
        conn = connect(self.settings.database_url, autocommit=True)
        try:
            r = ingest(conn, self.settings, profiles=[profile], embedder_factory=ef, chunk_configs=[cfg],
                       fetch_images=True, deactivate_missing=deactivate_missing)
        finally:
            conn.close()
        return {"status": r.status, "runId": r.run_id, "counts": r.counts, "errors": r.errors[:10]}


# -------------------------------------------------------------------------------------------- HTTP
def make_handler(settings: Settings, engine: SearchEngine | None, jobs: SyncJobs):
    token = (settings.service_token or "").encode()

    class Handler(BaseHTTPRequestHandler):
        server_version = "intoaec-kb"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # no queries or paths in logs
            pass

        def _authorised(self) -> bool:
            got = (self.headers.get("X-KB-Token") or "").encode()
            return bool(token) and hmac.compare_digest(got, token)

        def _json(self, code: int, obj: dict):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ServiceError(413, "request too large")
            raw = self.rfile.read(n) if n else b"{}"
            try:
                obj = json.loads(raw or b"{}")
            except ValueError:
                raise ServiceError(400, "body must be JSON") from None
            if not isinstance(obj, dict):
                raise ServiceError(400, "body must be a JSON object")
            return obj

        def _dispatch(self, method: str):
            path = self.path.split("?", 1)[0]
            if not self._authorised():
                self._json(401, {"error": "unauthorised"})
                return
            try:
                if method == "GET" and path == "/health":
                    st = jobs.status()
                    self._json(200, {"ok": True, "profile": engine.profile_id if engine else None,
                                     "searchReady": engine is not None, "syncRunning": st["running"]})
                elif method == "POST" and path == "/search":
                    if engine is None:
                        raise ServiceError(503, "search is not available")
                    b = self._body()
                    q = b.get("query")
                    if not isinstance(q, str) or not q.strip():
                        raise ServiceError(400, "query is required")
                    if len(q) > MAX_QUERY:
                        raise ServiceError(400, f"query longer than {MAX_QUERY} characters")
                    k = b.get("top_k", 8)
                    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= MAX_TOP_K:
                        raise ServiceError(400, f"top_k must be 1-{MAX_TOP_K}")
                    cat = b.get("category")
                    if cat is not None and (not isinstance(cat, str) or not cat.strip() or len(cat) > 200):
                        raise ServiceError(400, "category must be a short string")
                    try:
                        self._json(200, engine.search(q, k, cat))
                    except ServiceError:
                        raise
                    except Exception as exc:  # e.g. DB restarted: reconnect once
                        log.warning("search failed (%s); reconnecting", type(exc).__name__)
                        engine.reconnect()
                        self._json(200, engine.search(q, k, cat))
                elif method == "GET" and _IMG_RE.match(path):
                    m = _IMG_RE.match(path)
                    key = "images/" + m.group(1)
                    if engine is None or not engine.provider.exists(key):
                        self._json(404, {"error": "not found"})
                        return
                    data = engine.provider.read(key)
                    self.send_response(200)
                    self.send_header("Content-Type", _MIME[m.group(2)])
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "private, max-age=31536000, immutable")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                elif path == "/sync" and method == "GET":
                    self._json(200, jobs.status())
                elif path == "/sync" and method == "POST":
                    b = self._body()
                    started, st = jobs.start(bool(b.get("dry_run", False)))
                    self._json(202 if started else 409, st)
                else:
                    self._json(404, {"error": "not found"})
            except ServiceError as exc:
                self._json(exc.status, {"error": str(exc)})
            except Exception as exc:
                log.error("request failed: %s", type(exc).__name__)
                self._json(500, {"error": "internal error"})

        def do_GET(self):  # noqa: N802
            self._dispatch("GET")

        def do_POST(self):  # noqa: N802
            self._dispatch("POST")

    return Handler


def build_server(settings: Settings, host: str = "127.0.0.1", port: int | None = None,
                 engine: SearchEngine | None = None, load_engine: bool = True) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("the KB service binds to loopback only")
    if not settings.service_token or len(settings.service_token) < 24:
        raise SystemExit("KB_SERVICE_TOKEN is missing or shorter than 24 characters; "
                         "run `python -m kb.cli service-token` to create one")
    if engine is None and load_engine:
        engine = SearchEngine(settings)
    jobs = SyncJobs(settings, engine)
    httpd = ThreadingHTTPServer((host, settings.service_port if port is None else port), make_handler(settings, engine, jobs))
    httpd.daemon_threads = True
    httpd.jobs = jobs  # type: ignore[attr-defined]
    return httpd


def write_service_token(env_kb: Path, env_local: Path | None) -> dict:
    """Create KB_SERVICE_TOKEN (once) in .env.kb and copy it to the site's .env.local. Never printed."""
    import secrets

    def read(p: Path) -> list[str]:
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    lines = read(env_kb)
    existing = next((l.split("=", 1)[1].strip() for l in lines if l.startswith("KB_SERVICE_TOKEN=")), "")
    tok = existing if len(existing) >= 24 else secrets.token_urlsafe(32)
    out = {"env_kb": "kept" if existing == tok else "written"}
    if existing != tok:
        lines = [l for l in lines if not l.startswith("KB_SERVICE_TOKEN=")] + [f"KB_SERVICE_TOKEN={tok}"]
        env_kb.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if env_local is not None:
        ll = read(env_local)
        cur = next((l.split("=", 1)[1].strip() for l in ll if l.startswith("KB_SERVICE_TOKEN=")), None)
        if cur != tok:
            ll = [l for l in ll if not l.startswith("KB_SERVICE_TOKEN=")] + [f"KB_SERVICE_TOKEN={tok}"]
            if not any(l.startswith("KB_SERVICE_URL=") for l in ll):
                ll.append("KB_SERVICE_URL=http://127.0.0.1:8765")
            env_local.write_text("\n".join(ll) + "\n", encoding="utf-8")
            out["env_local"] = "written"
        else:
            out["env_local"] = "kept"
    return out
