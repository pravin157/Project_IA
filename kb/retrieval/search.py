"""Semantic (pgvector), lexical (PostgreSQL FTS) and hybrid (RRF) retrieval over published chunks.

* Vector search uses the SAME model/profile and query convention as the stored document vectors,
  cosine distance (``<=>``), ``ORDER BY distance, chunk_id`` and a bounded LIMIT, scoped to one
  profile and to the published (current, active) revision of each article.
* ``similarity = 1 - cosine distance`` is a raw score, not a probability or answer confidence.
* Exact mode compares against every vector of the profile (no index). ANN mode uses the profile's
  partial HNSW expression index; the query text must match the index expression exactly.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

import numpy as np
import psycopg
from psycopg import sql

from kb.config import validate_profile_id
from kb.db.repo import get_profile
from kb.storage.provider import LocalStorageProvider

MAX_TOP_K = 50
MAX_QUERY_CHARS = 2000
MAX_CATEGORIES = 20
RRF_K = 60


class SearchError(ValueError):
    pass


@dataclass
class ImageInfo:
    ordinal: int
    storage_key: str | None
    local_url: str | None
    file_exists: bool
    original_url: str | None
    description: str | None
    description_method: str | None
    needs_review: bool
    width: int | None
    height: int | None
    status: str


@dataclass
class Hit:
    rank: int
    article_id: str
    title: str
    category: str
    source_url: str | None
    heading_path: list[str]
    chunk_id: str
    evidence: str
    char_start: int
    char_end: int
    score: float
    distance: float | None = None
    images: list[ImageInfo] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SearchResponse:
    query: str
    mode: str
    profile_id: str | None
    level: str
    hits: list[Hit]
    timings_ms: dict

    def to_dict(self) -> dict:
        return {"query": self.query, "mode": self.mode, "profile_id": self.profile_id, "level": self.level,
                "timings_ms": self.timings_ms, "hits": [h.to_dict() for h in self.hits]}


def validate_request(query: str, top_k: int, categories: list[str] | None) -> tuple[str, int, list[str] | None]:
    if not isinstance(query, str) or not query.strip():
        raise SearchError("query must be a non-empty string")
    q = " ".join(query.split())
    if len(q) > MAX_QUERY_CHARS:
        raise SearchError(f"query longer than {MAX_QUERY_CHARS} characters")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= MAX_TOP_K:
        raise SearchError(f"top_k must be an integer between 1 and {MAX_TOP_K}")
    if categories is not None:
        if not isinstance(categories, (list, tuple)) or len(categories) > MAX_CATEGORIES or any(
            not isinstance(c, str) or not c.strip() or len(c) > 200 for c in categories
        ):
            raise SearchError("categories must be a list of up to 20 non-empty strings")
        categories = [c.strip() for c in categories]
    return q, top_k, categories


_SELECT_COLS = """c.chunk_id, c.article_id, c.title, c.category, c.source_url, c.heading_path, c.chunk_text,
                  c.char_start, c.char_end"""


def vector_chunks(conn: psycopg.Connection, profile_id: str, qvec: np.ndarray, limit: int,
                  categories: list[str] | None = None, ann: bool = False, ann_candidates: int | None = None,
                  ef_search: int | None = None) -> list[tuple]:
    """Return rows (chunk cols..., distance) ordered by cosine distance then chunk_id."""
    validate_profile_id(profile_id)
    prof = get_profile(conn, profile_id)
    if not prof:
        raise SearchError(f"unknown profile {profile_id}")
    dim = int(prof["dimension"])
    if qvec.shape != (dim,):
        raise SearchError(f"query vector has shape {qvec.shape}, profile expects ({dim},)")
    cat_filter = sql.SQL("AND c.category = ANY({})").format(sql.Placeholder("cats")) if categories else sql.SQL("")
    params = {"q": qvec.astype(np.float32), "pid": profile_id, "lim": limit, "cats": categories}
    if not ann:
        # Score the profile's rows first, then join. Joining first let the planner misestimate the
        # published_chunks join (29 est. vs ~11k actual rows across all chunking configs) and probe
        # chunk_embeddings once per published chunk: ~170 ms vs ~32 ms p50, identical results.
        query = sql.SQL(
            """WITH d AS MATERIALIZED (
                   SELECT chunk_id, embedding <=> {q} AS distance
                   FROM chunk_embeddings WHERE profile_id = {pid})
               SELECT {cols}, d.distance FROM d JOIN published_chunks c ON c.chunk_id = d.chunk_id
               WHERE true {cat}
               ORDER BY d.distance, c.chunk_id LIMIT {lim}"""
        ).format(cols=sql.SQL(_SELECT_COLS), q=sql.Placeholder("q"), pid=sql.Placeholder("pid"),
                 cat=cat_filter, lim=sql.Placeholder("lim"))
        return conn.execute(query, params).fetchall()
    # ANN: inner query must match the partial expression index exactly (literal profile id, typed cast).
    vt = sql.SQL("vector({})").format(sql.Literal(dim))
    params["cand"] = ann_candidates or max(limit * 4, 100)
    query = sql.SQL(
        """WITH nn AS MATERIALIZED (
               SELECT chunk_id, (embedding::{vt} <=> {q}::{vt}) AS distance
               FROM chunk_embeddings WHERE profile_id = {pidlit}
               ORDER BY embedding::{vt} <=> {q}::{vt} LIMIT {cand})
           SELECT {cols}, nn.distance FROM nn JOIN published_chunks c ON c.chunk_id = nn.chunk_id
           WHERE true {cat}
           ORDER BY nn.distance, c.chunk_id LIMIT {lim}"""
    ).format(vt=vt, q=sql.Placeholder("q"), pidlit=sql.Literal(profile_id), cand=sql.Placeholder("cand"),
             cols=sql.SQL(_SELECT_COLS), cat=cat_filter, lim=sql.Placeholder("lim"))
    with conn.transaction():
        if ef_search:
            conn.execute(sql.SQL("SET LOCAL hnsw.ef_search = {}").format(sql.Literal(int(ef_search))))
        return conn.execute(query, params).fetchall()


def lexical_chunks(conn: psycopg.Connection, chunking_config_id: str, query: str, limit: int,
                   categories: list[str] | None = None) -> list[tuple]:
    """PostgreSQL FTS baseline: OR of the query's English lexemes, ranked by ts_rank_cd.

    Returns rows (chunk cols..., rank) where higher rank is better.
    """
    cat_filter = sql.SQL("AND c.category = ANY({})").format(sql.Placeholder("cats")) if categories else sql.SQL("")
    query_sql = sql.SQL(
        """WITH q AS (SELECT NULLIF(replace(plainto_tsquery('english', {q})::text, ' & ', ' | '), '') AS t)
           SELECT {cols}, ts_rank_cd(c.fts, to_tsquery('english', q.t), 1) AS rank
           FROM published_chunks c, q
           WHERE q.t IS NOT NULL AND c.chunking_config_id = {cfg} AND c.fts @@ to_tsquery('english', q.t) {cat}
           ORDER BY rank DESC, c.chunk_id LIMIT {lim}"""
    ).format(q=sql.Placeholder("q"), cols=sql.SQL(_SELECT_COLS), cfg=sql.Placeholder("cfg"),
             cat=cat_filter, lim=sql.Placeholder("lim"))
    return conn.execute(query_sql, {"q": query, "cfg": chunking_config_id, "lim": limit, "cats": categories}).fetchall()


def rrf_fuse(lists: list[list[str]], k: int = RRF_K, weights: list[float] | None = None) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    weights = weights or [1.0] * len(lists)
    for w, lst in zip(weights, lists):
        for rank, item in enumerate(lst, 1):
            scores[item] = scores.get(item, 0.0) + w / (k + rank)
    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))


def collapse_articles(chunk_rows: list[tuple]) -> list[tuple]:
    """Keep the best-ranked chunk per article (rows must already be ordered best-first)."""
    seen, out = set(), []
    for r in chunk_rows:
        if r[1] not in seen:
            seen.add(r[1])
            out.append(r)
    return out


def images_for_chunks(conn: psycopg.Connection, chunk_ids: list[str], provider: LocalStorageProvider | None) -> dict:
    if not chunk_ids:
        return {}
    rows = conn.execute(
        """SELECT ci.chunk_id, r.ordinal, a.storage_key, r.original_url, r.description, r.description_method,
                  r.needs_review, a.width, a.height, r.status, a.sha256
           FROM chunk_image_refs ci JOIN article_image_refs r ON r.ref_id = ci.ref_id
           LEFT JOIN image_assets a ON a.sha256 = r.asset_sha256
           WHERE ci.chunk_id = ANY(%s) ORDER BY ci.chunk_id, r.ordinal""",
        (chunk_ids,),
    ).fetchall()
    out: dict[str, list[ImageInfo]] = {}
    for cid, ordinal, key, url, desc, method, review, w, h, status, sha in rows:
        exists = bool(key and provider and provider.exists(key))
        out.setdefault(cid, []).append(ImageInfo(
            ordinal=ordinal, storage_key=key, local_url=provider.url(key) if (key and provider and exists) else None,
            file_exists=exists, original_url=url, description=desc, description_method=method,
            needs_review=review, width=w, height=h, status=status))
    return out


class Searcher:
    def __init__(self, conn: psycopg.Connection, embedder_factory=None, provider: LocalStorageProvider | None = None,
                 statement_timeout_ms: int = 5000):
        self.conn = conn
        self.embedder_factory = embedder_factory
        self.provider = provider
        self._embedders: dict[str, object] = {}
        conn.execute(sql.SQL("SET statement_timeout = {}").format(sql.Literal(int(statement_timeout_ms))))

    def embedder(self, model_key: str):
        if model_key not in self._embedders:
            if self.embedder_factory is None:
                raise SearchError("no embedding model available for vector search")
            self._embedders.clear()  # keep one model in memory at a time
            self._embedders[model_key] = self.embedder_factory(model_key)
        return self._embedders[model_key]

    def search(self, query: str, *, top_k: int = 5, profile_id: str | None = None, mode: str = "vector",
               categories: list[str] | None = None, level: str = "article", ann: bool = False,
               ef_search: int | None = None, chunking_config_id: str | None = None,
               with_images: bool = True) -> SearchResponse:
        from kb.embeddings.base import parse_profile_id

        q, top_k, categories = validate_request(query, top_k, categories)
        if mode not in ("vector", "lexical", "hybrid"):
            raise SearchError("mode must be vector, lexical or hybrid")
        if level not in ("article", "chunk"):
            raise SearchError("level must be article or chunk")
        timings: dict = {}
        pool = max(top_k * 10, 100) if level == "article" else top_k
        vec_rows: list[tuple] = []
        lex_rows: list[tuple] = []
        pdef = None
        if mode in ("vector", "hybrid"):
            if not profile_id:
                raise SearchError("profile_id is required for vector search")
            pdef = parse_profile_id(profile_id)
            emb = self.embedder(pdef.model_key)
            t0 = time.perf_counter()
            qvec = emb.embed_query(q)
            timings["embed_ms"] = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            vec_rows = vector_chunks(self.conn, profile_id, qvec, pool, categories, ann=ann, ef_search=ef_search)
            timings["db_vector_ms"] = (time.perf_counter() - t0) * 1000
        if mode in ("lexical", "hybrid"):
            cfg = chunking_config_id or (pdef.chunking_config_id if pdef else None)
            if not cfg:
                raise SearchError("chunking_config_id (or profile_id) is required for lexical search")
            t0 = time.perf_counter()
            lex_rows = lexical_chunks(self.conn, cfg, q, pool, categories)
            timings["db_lexical_ms"] = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        if mode == "vector":
            ranked = [(r, 1.0 - float(r[-1]), float(r[-1])) for r in vec_rows]
        elif mode == "lexical":
            ranked = [(r, float(r[-1]), None) for r in lex_rows]
        else:
            by_id = {r[0]: r for r in vec_rows}
            for r in lex_rows:
                by_id.setdefault(r[0], r)
            dist = {r[0]: float(r[-1]) for r in vec_rows}
            fused = rrf_fuse([[r[0] for r in vec_rows], [r[0] for r in lex_rows]])
            ranked = [(by_id[cid], score, dist.get(cid)) for cid, score in fused]
        if level == "article":
            seen, kept = set(), []
            for item in ranked:
                if item[0][1] not in seen:
                    seen.add(item[0][1])
                    kept.append(item)
            ranked = kept
        ranked = ranked[:top_k]
        imgs = images_for_chunks(self.conn, [r[0][0] for r in ranked], self.provider) if with_images else {}
        hits = [
            Hit(rank=i, article_id=r[1], title=r[2], category=r[3], source_url=r[4], heading_path=list(r[5] or []),
                chunk_id=r[0], evidence=r[6], char_start=r[7], char_end=r[8], score=round(score, 6),
                distance=None if dist is None else round(dist, 6), images=imgs.get(r[0], []))
            for i, (r, score, dist) in enumerate(ranked, 1)
        ]
        timings["post_ms"] = (time.perf_counter() - t0) * 1000
        timings = {k: round(v, 3) for k, v in timings.items()}
        return SearchResponse(q, mode, profile_id, level, hits, timings)
