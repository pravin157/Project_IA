"""Incremental, resumable ingestion: Markdown -> revisions/chunks/images -> embeddings -> publish.

Safety model
------------
* Content-addressed revisions: (article_id, content_sha256) is unique, so re-running an identical
  import creates nothing new. Chunk ids are deterministic per (article, content, chunk config, ordinal).
* Embeddings are written per batch and committed (checkpoints). A rerun only embeds what is missing;
  vectors are also reused across revisions when the exact model input (input_sha256) is unchanged.
* Publish pointer: ``articles.current_revision_id`` moves to a new revision only after that revision's
  chunks have vectors for every required profile, in one final transaction. A failed or partial run
  therefore never replaces valid published data; search keeps serving the previous revision.
* Articles missing from the source are reported; they are soft-deactivated only with
  ``deactivate_missing=True`` (never deleted). Image files are never deleted.
"""
from __future__ import annotations

import concurrent.futures as cf
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from kb.config import Settings
from kb.content.chunker import Chunk, ChunkingConfig, chunk_article
from kb.content.inventory import Inventory, SourceFile, git_revision, scan
from kb.content.tokens import TokenCounter, reference_counter
from kb.db.repo import active_profile, ensure_chunking_config, ensure_profile
from kb.embeddings.base import Embedder, input_hash, parse_profile_id
from kb.storage import images as img
from kb.storage.provider import LocalStorageProvider

log = logging.getLogger(__name__)

EmbedderFactory = Callable[[str], Embedder]


@dataclass
class IngestResult:
    run_id: int | None
    status: str
    counts: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    timings: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- images

def _sanitize(exc: BaseException) -> str:
    """Error text without local filesystem paths (stored in the DB and reports)."""
    import re

    msg = re.sub(r"[A-Za-z]:\\[^'\"]*|/(?:Users|home)/[^'\"]*", "<path>", str(exc).splitlines()[0] if str(exc) else "")
    return f"{exc.__class__.__name__}: {msg}"[:200]


class ImageResolver:
    """Fetch/validate/store images once per URL; reuse verified files from earlier runs."""

    def __init__(self, conn: psycopg.Connection, settings: Settings, provider: LocalStorageProvider,
                 fetch_enabled: bool = True, workers: int = 8):
        self.conn = conn
        self.settings = settings
        self.provider = provider
        self.fetch_enabled = fetch_enabled
        self.workers = workers
        self.by_url: dict[str, img.StoredImage | str] = {}
        rows = conn.execute(
            """SELECT DISTINCT ON (r.original_url) r.original_url, a.sha256, a.storage_key, a.mime_type,
                      a.width, a.height, a.bytes
               FROM article_image_refs r JOIN image_assets a ON a.sha256 = r.asset_sha256
               WHERE r.status = 'stored' AND r.original_url IS NOT NULL"""
        ).fetchall()
        for url, sha, key, mime, w, h, b in rows:
            if provider.verify(key, sha):
                self.by_url[url] = img.StoredImage(sha, key, mime, w, h, b)
        self.stats = {"reused": 0, "fetched": 0, "failed": 0, "rejected": 0}

    def prefetch(self, urls: Iterable[str]) -> None:
        todo = sorted({u for u in urls if u and u not in self.by_url})
        if not todo:
            return
        if not self.fetch_enabled:
            for u in todo:
                self.by_url[u] = "failed: fetching disabled for this run"
            return
        import requests

        session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=self.workers, pool_maxsize=self.workers)
        session.mount("https://", adapter)

        def work(url: str):
            try:
                data = img.fetch_url(url, self.settings.image_fetch_allowlist, session)
                return url, img.store_bytes(self.provider, data)
            except img.ImageRejected as exc:
                return url, f"rejected: {exc}"
            except Exception as exc:
                return url, f"failed: {_sanitize(exc)}"

        log.info("fetching %d image(s) with %d workers", len(todo), self.workers)
        with cf.ThreadPoolExecutor(self.workers) as pool:
            for i, (url, res) in enumerate(pool.map(work, todo), 1):
                self.by_url[url] = res
                if isinstance(res, img.StoredImage):
                    self.stats["fetched"] += 1
                elif res.startswith("rejected"):
                    self.stats["rejected"] += 1
                else:
                    self.stats["failed"] += 1
                if i % 200 == 0:
                    log.info("images: %d/%d", i, len(todo))

    def resolve(self, target: str, sf: SourceFile) -> tuple[str, img.StoredImage | None, str | None]:
        """Return (status, stored, reason)."""
        if "://" not in target:
            try:
                path = img.resolve_local(target, (self.settings.content_root / sf.rel_path).parent,
                                         [self.settings.content_root])
                return "stored", img.store_bytes(self.provider, path.read_bytes()), None
            except img.ImageRejected as exc:
                return "rejected", None, str(exc)
        res = self.by_url.get(target)
        if res is None:
            if not img.is_allowed_url(target, self.settings.image_fetch_allowlist):
                return "rejected", None, "host/path not in the fetch allowlist"
            self.prefetch([target])
            res = self.by_url[target]
        if isinstance(res, img.StoredImage):
            return "stored", res, None
        status, _, reason = res.partition(": ")
        return ("rejected" if status == "rejected" else "failed"), None, reason


def _upsert_asset(conn: psycopg.Connection, s: img.StoredImage) -> None:
    conn.execute(
        """INSERT INTO image_assets (sha256, storage_key, mime_type, width, height, bytes)
           VALUES (%s, %s, %s, %s, %s, %s)
           ON CONFLICT (sha256) DO UPDATE SET verified_at = now()""",
        (s.sha256, s.storage_key, s.mime_type, s.width, s.height, s.bytes),
    )


# --------------------------------------------------------------------------- revisions / chunks

def _ensure_article_and_revision(conn: psycopg.Connection, sf: SourceFile, run_id: int | None,
                                 source_commit: str | None) -> tuple[int, bool]:
    conn.execute(
        """INSERT INTO articles (article_id, title, parent_category, category, category_path, rel_path, source_url)
           VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (article_id) DO NOTHING""",
        (sf.article_id, sf.title, sf.parent_category, sf.category, sf.category_path, sf.rel_path, sf.source_url),
    )
    row = conn.execute(
        "SELECT revision_id FROM article_revisions WHERE article_id = %s AND content_sha256 = %s",
        (sf.article_id, sf.content_sha256),
    ).fetchone()
    if row:
        return row[0], False
    p = sf.parsed
    rid = conn.execute(
        """INSERT INTO article_revisions (article_id, content_sha256, rel_path, title, frontmatter, tags,
               raw_markdown, normalized_markdown, plain_text, source_commit, ingestion_run_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING revision_id""",
        (sf.article_id, sf.content_sha256, sf.rel_path, sf.title, Jsonb(p.frontmatter),
         [str(t) for t in p.frontmatter.get("tags", [])] if isinstance(p.frontmatter.get("tags"), list) else [],
         p.raw_markdown, p.normalized_markdown, p.plain_text, source_commit, run_id),
    ).fetchone()[0]
    return rid, True


def _insert_image_refs(conn: psycopg.Connection, sf: SourceFile, revision_id: int, resolver: ImageResolver) -> dict:
    stats = {"stored": 0, "failed": 0, "rejected": 0}
    existing = {r[0] for r in conn.execute(
        "SELECT ordinal FROM article_image_refs WHERE revision_id = %s", (revision_id,)).fetchall()}
    for ref in sf.parsed.images:
        if ref.ordinal in existing:
            continue
        status, stored, reason = resolver.resolve(ref.target, sf)
        if stored:
            _upsert_asset(conn, stored)
        desc, review = img.describe(sf.title, ref.heading_path, ref.alt_text, ref.context_before, ref.context_after)
        conn.execute(
            """INSERT INTO article_image_refs (revision_id, article_id, ordinal, char_offset, syntax, original_url,
                   original_filename, asset_sha256, status, failure_reason, alt_text, heading_path, context_before,
                   context_after, description, description_method, description_version, needs_review)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (revision_id, sf.article_id, ref.ordinal, ref.char_offset, ref.syntax,
             ref.target if "://" in ref.target else None,
             img.original_filename(ref.target) if "://" in ref.target else ref.target.rsplit("/", 1)[-1][:255],
             stored.sha256 if stored else None, status, reason, ref.alt_text, ref.heading_path,
             ref.context_before, ref.context_after, desc, img.DESCRIPTION_METHOD, img.DESCRIPTION_VERSION, review),
        )
        stats[status] += 1
    return stats


def _retry_failed_refs(conn: psycopg.Connection, sf: SourceFile, revision_id: int, resolver: ImageResolver) -> int:
    fixed = 0
    rows = conn.execute(
        "SELECT ref_id, original_url FROM article_image_refs WHERE revision_id = %s AND status = 'failed'",
        (revision_id,),
    ).fetchall()
    for ref_id, url in rows:
        if not url:
            continue
        resolver.by_url.pop(url, None)
        status, stored, reason = resolver.resolve(url, sf)
        if stored:
            _upsert_asset(conn, stored)
            conn.execute(
                "UPDATE article_image_refs SET status='stored', asset_sha256=%s, failure_reason=NULL WHERE ref_id=%s",
                (stored.sha256, ref_id),
            )
            fixed += 1
    return fixed


def _ensure_chunks(conn: psycopg.Connection, sf: SourceFile, revision_id: int, cfg: ChunkingConfig,
                   counter: TokenCounter) -> tuple[int, bool]:
    n = conn.execute(
        "SELECT count(*) FROM article_chunks WHERE revision_id = %s AND chunking_config_id = %s",
        (revision_id, cfg.config_id),
    ).fetchone()[0]
    if n:
        return n, False
    chunks: list[Chunk] = chunk_article(sf.article_id, sf.parsed, cfg, counter)
    ref_ids = dict(conn.execute(
        "SELECT ordinal, ref_id FROM article_image_refs WHERE revision_id = %s", (revision_id,)).fetchall())
    with conn.cursor() as cur:
        for c in chunks:
            cur.execute(
                """INSERT INTO article_chunks (chunk_id, revision_id, article_id, chunking_config_id, ordinal,
                       heading_path, heading_text, char_start, char_end, chunk_text, embed_text, embed_text_sha256,
                       token_count, embed_token_count)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (c.chunk_id, revision_id, sf.article_id, cfg.config_id, c.ordinal, c.heading_path,
                 " ".join(c.heading_path), c.char_start, c.char_end, c.chunk_text, c.embed_text,
                 c.embed_text_sha256, c.token_count, c.embed_token_count),
            )
            for o in c.image_ordinals:
                if o in ref_ids:
                    cur.execute("INSERT INTO chunk_image_refs (chunk_id, ref_id) VALUES (%s, %s)", (c.chunk_id, ref_ids[o]))
    return len(chunks), True


# --------------------------------------------------------------------------- embeddings

def embed_missing(conn: psycopg.Connection, profile_id: str, revision_ids: list[int], embedder: Embedder,
                  batch_size: int = 64, run_id: int | None = None) -> dict:
    """Embed chunks of the given revisions that lack a vector for ``profile_id``. Commits per batch."""
    if not conn.autocommit:
        raise ValueError("embed_missing() needs an autocommit connection")
    pdef = parse_profile_id(profile_id)
    if embedder.spec.model_id != pdef.spec.model_id or embedder.spec.revision != pdef.spec.revision:
        raise RuntimeError(f"embedder {embedder.spec.model_id} does not match profile {profile_id}")
    rows = conn.execute(
        """SELECT c.chunk_id, c.embed_text FROM article_chunks c
           LEFT JOIN chunk_embeddings e ON e.chunk_id = c.chunk_id AND e.profile_id = %s
           WHERE c.revision_id = ANY(%s) AND c.chunking_config_id = %s AND e.chunk_id IS NULL
           ORDER BY c.article_id, c.ordinal""",
        (profile_id, revision_ids, pdef.chunking_config_id),
    ).fetchall()
    stats = {"missing": len(rows), "reused": 0, "embedded": 0, "seconds": 0.0, "batches": 0}
    if not rows:
        return stats
    hashes = [input_hash(profile_id, pdef.spec.document_prefix + t) for _, t in rows]
    # Reuse vectors whose exact model input is unchanged (e.g. untouched sections of an edited article).
    reuse = dict(conn.execute(
        "SELECT DISTINCT ON (input_sha256) input_sha256, embedding FROM chunk_embeddings "
        "WHERE profile_id = %s AND input_sha256 = ANY(%s)",
        (profile_id, hashes),
    ).fetchall())
    todo = []
    with conn.transaction():
        for (cid, text), h in zip(rows, hashes):
            if h in reuse:
                conn.execute(
                    "INSERT INTO chunk_embeddings (profile_id, chunk_id, embedding, dims, input_sha256) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (profile_id, cid, reuse[h], embedder.dimension, h),
                )
                stats["reused"] += 1
            else:
                todo.append((cid, text, h))
    t0 = time.perf_counter()
    for i in range(0, len(todo), batch_size):
        batch = todo[i:i + batch_size]
        vecs = embedder.embed_documents([t for _, t, _ in batch])
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunk_embeddings (profile_id, chunk_id, embedding, dims, input_sha256) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    [(profile_id, cid, np.asarray(v, dtype=np.float32), embedder.dimension, h)
                     for (cid, _, h), v in zip(batch, vecs)],
                )
            if run_id:
                conn.execute(
                    "UPDATE ingestion_runs SET checkpoint = %s WHERE run_id = %s",
                    (Jsonb({"profile_id": profile_id, "embedded": i + len(batch), "of": len(todo)}), run_id),
                )
        stats["embedded"] += len(batch)
        stats["batches"] += 1
        if stats["batches"] % 10 == 0:
            log.info("%s: embedded %d/%d", profile_id, stats["embedded"], len(todo))
    stats["seconds"] = round(time.perf_counter() - t0, 3)
    if stats["embedded"]:
        stats["chunks_per_second"] = round(stats["embedded"] / max(stats["seconds"], 1e-9), 2)
    return stats


# --------------------------------------------------------------------------- orchestration

def _start_run(conn, inv: Inventory, source_commit, profiles, kind="ingest") -> int:
    with conn.transaction():
        return conn.execute(
            "INSERT INTO ingestion_runs (kind, source_commit, manifest_sha256, profile_ids) VALUES (%s,%s,%s,%s) "
            "RETURNING run_id",
            (kind, source_commit, inv.manifest_sha256, profiles),
        ).fetchone()[0]


def _finish_run(conn, run_id, status, counts, errors, timings) -> None:
    with conn.transaction():
        conn.execute(
            "UPDATE ingestion_runs SET status=%s, finished_at=now(), counts=%s, errors=%s, timings=%s WHERE run_id=%s",
            (status, Jsonb(counts), Jsonb(errors[:200]), Jsonb(timings), run_id),
        )


def ingest(
    conn: psycopg.Connection,
    settings: Settings,
    *,
    profiles: list[str],
    embedder_factory: EmbedderFactory | None,
    chunk_configs: list[ChunkingConfig] | None = None,
    counter: TokenCounter | None = None,
    inventory: Inventory | None = None,
    fetch_images: bool = True,
    retry_failed_images: bool = True,
    deactivate_missing: bool = False,
    partial_source: bool = False,
    dry_run: bool = False,
    batch_size: int | None = None,
    publish: bool = True,
) -> IngestResult:
    if not conn.autocommit:
        raise ValueError("ingest() needs an autocommit connection; each block opens its own transaction")
    # ``partial_source``: ``inventory`` holds only some articles (one upload), so nothing can be called missing.
    if partial_source and (inventory is None or deactivate_missing):
        raise ValueError("partial_source needs an explicit inventory and cannot deactivate missing articles")
    t_start = time.perf_counter()
    timings: dict = {}
    errors: list = []
    counter = counter or reference_counter()
    inv = inventory or scan(settings.content_root)
    timings["scan_s"] = round(time.perf_counter() - t_start, 3)
    profile_defs = [parse_profile_id(p) for p in profiles]
    cfgs = {c.config_id: c for c in (chunk_configs or [ChunkingConfig()])}
    for p in profile_defs:
        if p.chunking_config_id not in cfgs:
            raise ValueError(f"profile {p.profile_id} needs chunk config {p.chunking_config_id}; pass it explicitly")
    counts: dict = {"articles_in_source": len(inv.files), "source_errors": len(inv.errors),
                    "source_skipped": len(inv.skipped)}
    errors += [{"stage": "scan", **e} for e in inv.errors]

    if dry_run:
        n_chunks = {cid: sum(len(chunk_article(f.article_id, f.parsed, c, counter)) for f in inv.files)
                    for cid, c in cfgs.items()}
        counts.update({"would_chunk": n_chunks, "image_refs": sum(len(f.parsed.images) for f in inv.files)})
        known = dict(conn.execute("SELECT article_id, content_sha256 FROM article_revisions r "
                                  "JOIN articles a USING (article_id) WHERE a.current_revision_id = r.revision_id").fetchall())
        counts["new_articles"] = sum(1 for f in inv.files if f.article_id not in known)
        counts["changed_articles"] = sum(1 for f in inv.files if f.article_id in known and known[f.article_id] != f.content_sha256)
        counts["unchanged_articles"] = sum(1 for f in inv.files if known.get(f.article_id) == f.content_sha256)
        counts["missing_from_source"] = sorted(set(known) - {f.article_id for f in inv.files})
        return IngestResult(None, "dry_run", counts, errors, timings)

    source_commit = git_revision(settings.content_root)
    run_id = _start_run(conn, inv, source_commit, profiles)
    status = "succeeded"
    try:
        with conn.transaction():
            for c in cfgs.values():
                ensure_chunking_config(conn, c)

        # 1. revisions + image refs + chunks (one transaction per article)
        provider = LocalStorageProvider(settings.image_storage_root, settings.image_base_url)
        resolver = ImageResolver(conn, settings, provider, fetch_enabled=fetch_images)
        known_shas = {(a, s) for a, s in conn.execute("SELECT article_id, content_sha256 FROM article_revisions")}
        new_urls = [r.target for f in inv.files if (f.article_id, f.content_sha256) not in known_shas
                    for r in f.parsed.images if "://" in r.target]
        t0 = time.perf_counter()
        resolver.prefetch(new_urls)
        timings["image_fetch_s"] = round(time.perf_counter() - t0, 3)

        t0 = time.perf_counter()
        revisions: dict[str, int] = {}
        c_new_rev = c_new_chunks = 0
        img_stats = {"stored": 0, "failed": 0, "rejected": 0, "retried_ok": 0}
        for sf in inv.files:
            try:
                with conn.transaction():
                    rid, created = _ensure_article_and_revision(conn, sf, run_id, source_commit)
                    c_new_rev += created
                    for k, v in _insert_image_refs(conn, sf, rid, resolver).items():
                        img_stats[k] += v
                    if retry_failed_images and fetch_images and not created:
                        img_stats["retried_ok"] += _retry_failed_refs(conn, sf, rid, resolver)
                    for c in cfgs.values():
                        n, made = _ensure_chunks(conn, sf, rid, c, counter)
                        c_new_chunks += n if made else 0
                revisions[sf.article_id] = rid
            except Exception as exc:
                status = "partial"
                errors.append({"stage": "chunk", "article_id": sf.article_id, "error": f"{exc.__class__.__name__}: {exc}"[:300]})
        timings["revisions_chunks_s"] = round(time.perf_counter() - t0, 3)
        counts.update({"new_revisions": c_new_rev, "new_chunks": c_new_chunks, "image_refs_new": img_stats,
                       "images": resolver.stats})

        # 2. embeddings per profile (one model in memory at a time)
        emb_stats = {}
        rev_ids = list(revisions.values())
        for p in profile_defs:
            with conn.transaction():
                ensure_profile(conn, p.profile_id)
            need = conn.execute(
                """SELECT count(*) FROM article_chunks c LEFT JOIN chunk_embeddings e
                       ON e.chunk_id = c.chunk_id AND e.profile_id = %s
                   WHERE c.revision_id = ANY(%s) AND c.chunking_config_id = %s AND e.chunk_id IS NULL""",
                (p.profile_id, rev_ids, p.chunking_config_id),
            ).fetchone()[0]
            if need == 0:
                emb_stats[p.profile_id] = {"missing": 0, "embedded": 0, "reused": 0}
                continue
            if embedder_factory is None:
                raise RuntimeError("embeddings are missing but no embedder is available")
            try:
                embedder = embedder_factory(p.model_key)
                emb_stats[p.profile_id] = embed_missing(conn, p.profile_id, rev_ids, embedder,
                                                        batch_size or settings.embedding_batch_size, run_id)
                del embedder
            except Exception as exc:
                status = "partial"
                errors.append({"stage": "embed", "profile_id": p.profile_id, "error": f"{exc.__class__.__name__}: {exc}"[:300]})
        counts["embeddings"] = emb_stats

        # 3. publish: move pointers only for revisions whose chunks are fully embedded
        t0 = time.perf_counter()
        required = [p.profile_id for p in profile_defs]
        act = active_profile(conn)
        if act and act not in required:
            required.append(act)
        published = unchanged = blocked = 0
        if publish:
            with conn.transaction():
                for sf in inv.files:
                    rid = revisions.get(sf.article_id)
                    if rid is None:
                        continue
                    ok = True
                    for pid in required:
                        cfg_id = parse_profile_id(pid).chunking_config_id
                        missing = conn.execute(
                            """SELECT count(*) FROM article_chunks c LEFT JOIN chunk_embeddings e
                                   ON e.chunk_id = c.chunk_id AND e.profile_id = %s
                               WHERE c.revision_id = %s AND c.chunking_config_id = %s AND e.chunk_id IS NULL""",
                            (pid, rid, cfg_id),
                        ).fetchone()[0]
                        has_chunks = conn.execute(
                            "SELECT count(*) FROM article_chunks WHERE revision_id=%s AND chunking_config_id=%s",
                            (rid, cfg_id)).fetchone()[0]
                        if missing or (has_chunks == 0 and sf.parsed.plain_text.strip()):
                            ok = False
                    if not ok:
                        blocked += 1
                        continue
                    cur = conn.execute(
                        """UPDATE articles SET current_revision_id = %s, title = %s, parent_category = %s, category = %s,
                               category_path = %s, rel_path = %s, source_url = %s, is_active = true,
                               deactivated_at = NULL, updated_at = now()
                           WHERE article_id = %s AND (current_revision_id IS DISTINCT FROM %s OR NOT is_active
                               OR title IS DISTINCT FROM %s OR rel_path IS DISTINCT FROM %s OR category IS DISTINCT FROM %s)""",
                        (rid, sf.title, sf.parent_category, sf.category, sf.category_path, sf.rel_path,
                         sf.source_url, sf.article_id, rid, sf.title, sf.rel_path, sf.category),
                    )
                    if cur.rowcount:
                        published += 1
                    else:
                        unchanged += 1
                source_ids = [f.article_id for f in inv.files]
                missing_ids = [] if partial_source else [r[0] for r in conn.execute(
                    "SELECT article_id FROM articles WHERE is_active AND NOT (article_id = ANY(%s)) ORDER BY 1",
                    (source_ids,)).fetchall()]
                if missing_ids and deactivate_missing and not inv.errors:
                    conn.execute(
                        "UPDATE articles SET is_active = false, deactivated_at = now() WHERE article_id = ANY(%s)",
                        (missing_ids,),
                    )
                counts["missing_from_source"] = missing_ids
                counts["deactivated"] = missing_ids if (deactivate_missing and not inv.errors) else []
        if blocked:
            status = "partial"
        counts.update({"published_changed": published, "published_unchanged": unchanged, "publish_blocked": blocked})
        timings["publish_s"] = round(time.perf_counter() - t0, 3)
    except Exception as exc:
        status = "failed"
        errors.append({"stage": "run", "error": f"{exc.__class__.__name__}: {exc}"[:500]})
        log.exception("ingestion failed")
    timings["total_s"] = round(time.perf_counter() - t_start, 3)
    _finish_run(conn, run_id, status, counts, errors, timings)
    return IngestResult(run_id, status, counts, errors, timings)
