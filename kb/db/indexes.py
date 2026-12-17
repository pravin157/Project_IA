"""Per-profile ANN indexes on the shared chunk_embeddings table.

Each index is a PARTIAL EXPRESSION index:

    CREATE INDEX ce_hnsw_<profile> ON chunk_embeddings
        USING hnsw ((embedding::vector(D)) vector_cosine_ops) WHERE profile_id = '<profile>';

so vectors of different models/dimensions are never mixed in one index, and a query uses it only
when it repeats the same cast and the same literal profile filter (see retrieval.search.vector_chunks).
Index names are derived from validated profile ids (never from free user input) and quoted.
"""
from __future__ import annotations

import re
import time

import psycopg
from psycopg import sql

from kb.config import validate_profile_id
from kb.db.repo import get_profile

_PREFIX = {"hnsw": "ce_hnsw_", "ivfflat": "ce_ivf_"}


def index_name(kind: str, profile_id: str) -> str:
    validate_profile_id(profile_id)
    if kind not in _PREFIX:
        raise ValueError("kind must be hnsw or ivfflat")
    name = _PREFIX[kind] + re.sub(r"[^a-z0-9]+", "_", profile_id)
    return name[:63]


def create_ann_index(conn: psycopg.Connection, profile_id: str, kind: str = "hnsw", *, m: int = 16,
                     ef_construction: int = 64, lists: int | None = None, maintenance_work_mem: str = "256MB") -> dict:
    prof = get_profile(conn, profile_id)
    if not prof:
        raise ValueError(f"unknown profile {profile_id}")
    dim = int(prof["dimension"])
    name = index_name(kind, profile_id)
    n_rows = conn.execute("SELECT count(*) FROM chunk_embeddings WHERE profile_id = %s", (profile_id,)).fetchone()[0]
    if kind == "hnsw":
        with_clause = sql.SQL("WITH (m = {}, ef_construction = {})").format(sql.Literal(int(m)), sql.Literal(int(ef_construction)))
        params = {"m": m, "ef_construction": ef_construction}
    else:
        lists = lists or max(1, round(n_rows ** 0.5))
        with_clause = sql.SQL("WITH (lists = {})").format(sql.Literal(int(lists)))
        params = {"lists": lists}
    stmt = sql.SQL(
        "CREATE INDEX IF NOT EXISTS {name} ON chunk_embeddings USING {kind} ((embedding::vector({dim})) {ops}) "
        "{with_clause} WHERE profile_id = {pid}"
    ).format(name=sql.Identifier(name), kind=sql.SQL(kind), dim=sql.Literal(dim), ops=sql.SQL("vector_cosine_ops"),
             with_clause=with_clause, pid=sql.Literal(profile_id))
    t0 = time.perf_counter()
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL maintenance_work_mem = {}").format(sql.Literal(maintenance_work_mem)))
        conn.execute("SET LOCAL statement_timeout = 0")
        conn.execute(stmt)
    build_s = time.perf_counter() - t0
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout = 0")
        conn.execute("ANALYZE chunk_embeddings")
    size = conn.execute("SELECT pg_relation_size(to_regclass(%s))", (name,)).fetchone()[0]
    return {"index": name, "kind": kind, "profile_id": profile_id, "rows": n_rows, "dimension": dim,
            "build_seconds": round(build_s, 3), "size_bytes": size, "params": params}


def drop_ann_index(conn: psycopg.Connection, profile_id: str, kind: str = "hnsw") -> None:
    """Drop only an index this module created (name prefix enforced)."""
    name = index_name(kind, profile_id)
    with conn.transaction():
        conn.execute(sql.SQL("DROP INDEX IF EXISTS {}").format(sql.Identifier(name)))


def list_ann_indexes(conn: psycopg.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT indexname, indexdef, pg_relation_size(to_regclass(indexname)) FROM pg_indexes
           WHERE tablename = 'chunk_embeddings' AND (indexname LIKE 'ce\\_hnsw\\_%' OR indexname LIKE 'ce\\_ivf\\_%')
           ORDER BY 1"""
    ).fetchall()
    return [{"index": r[0], "definition": r[1], "size_bytes": r[2]} for r in rows]
