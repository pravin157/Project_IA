"""Benchmark runner: every query executes against the local PostgreSQL/pgvector database.

A *system* is one retrieval configuration:
    {"name": ..., "mode": "lexical" | "vector" | "hybrid", "profile_id": ..., "chunking_config_id": ...,
     "ann": False, "ef_search": None, "probes": None}
Model ranking always uses exact vector search (ann=False) with identical corpus, chunks, queries,
filters and cut-offs. ANN is evaluated separately against exact results of the same profile.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import platform
import time
from pathlib import Path

import psycopg
from psycopg import sql

from kb.config import Settings
from kb.embeddings.base import parse_profile_id
from kb.evaluation import metrics as M
from kb.retrieval.search import Searcher, collapse_articles, lexical_chunks, rrf_fuse, vector_chunks

log = logging.getLogger(__name__)
POOL = 200          # chunks retrieved per query before article collapse
ARTICLE_K = 10
ART_KEYS = [f"{m}@{k}" for m in ("hit", "recall", "precision") for k in M.KS] + ["mrr@10", "ndcg@10", "strict_hit@1"]
EV_KEYS = [f"evidence_hit@{k}" for k in M.KS] + ["evidence_mrr@10"]


def rss_mb() -> float:
    import psutil

    return psutil.Process().memory_info().rss / 2**20


def environment(conn: psycopg.Connection) -> dict:
    import numpy
    import psutil

    env = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "numpy": numpy.__version__,
        "gpu": "none used (CPU inference; Intel Iris Xe iGPU not used by torch)",
    }
    try:
        import psycopg as _p
        import sentence_transformers
        import torch
        import transformers

        env.update({"torch": torch.__version__, "torch_threads": torch.get_num_threads(),
                    "transformers": transformers.__version__, "sentence_transformers": sentence_transformers.__version__,
                    "psycopg": _p.__version__})
    except Exception:
        pass
    env["postgres"] = conn.execute("SELECT version()").fetchone()[0].split(",")[0]
    env["pgvector"] = conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()[0]
    return env


def _rank(conn, system: dict, query: str, embedder=None) -> tuple[list[tuple], dict]:
    """Return ranked chunk rows (chunk_id, article_id, title, ..., char_start, char_end, score) and timings (ms)."""
    t: dict = {}
    mode = system["mode"]
    vec_rows, lex_rows = [], []
    if mode in ("vector", "hybrid"):
        t0 = time.perf_counter()
        qvec = embedder.embed_query(query)
        t["embed_ms"] = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        vec_rows = vector_chunks(conn, system["profile_id"], qvec, POOL, ann=system.get("ann", False),
                                 ann_candidates=system.get("ann_candidates"), ef_search=system.get("ef_search"))
        t["db_ms"] = (time.perf_counter() - t0) * 1000
    if mode in ("lexical", "hybrid"):
        t0 = time.perf_counter()
        lex_rows = lexical_chunks(conn, system["chunking_config_id"], query, POOL)
        t["db_lexical_ms"] = (time.perf_counter() - t0) * 1000
    if mode == "vector":
        ranked = [(r, 1.0 - float(r[-1])) for r in vec_rows]
    elif mode == "lexical":
        ranked = [(r, float(r[-1])) for r in lex_rows]
    else:
        by_id = {r[0]: r for r in vec_rows}
        for r in lex_rows:
            by_id.setdefault(r[0], r)
        ranked = [(by_id[c], s) for c, s in rrf_fuse([[r[0] for r in vec_rows], [r[0] for r in lex_rows]],
                                                        k=system.get("rrf_k", 60))]
    return ranked, t


def run_system(conn, system: dict, cases: list[dict], embedder=None) -> list[dict]:
    return score_cases(system, cases, lambda query: _rank(conn, system, query, embedder))


def score_cases(system: dict, cases: list[dict], rank) -> list[dict]:
    """``rank(query)`` returns (ranked chunk rows with scores, timings), see ``_rank``."""
    out = []
    for c in cases:
        ranked, t = rank(c["query"])
        chunk_rows = [r for r, _ in ranked]
        score = {r[0]: s for r, s in ranked}
        arts = collapse_articles(chunk_rows)[:ARTICLE_K]
        rec = {
            "system": system["name"], "query_id": c["query_id"], "query": c["query"], "split": c["split"],
            "query_type": c["query_type"], "module": c["module"], "answerable": c["answerable"],
            "relevant": c["relevant"],
            "top_articles": [{"rank": i, "article_id": r[1], "title": r[2], "category": r[3], "chunk_id": r[0],
                              "heading_path": list(r[5] or []), "score": round(score[r[0]], 6),
                              "grade": c["relevant"].get(r[1])}
                             for i, r in enumerate(arts, 1)],
            "top_chunks": [r[0] for r in chunk_rows[:10]],
            "top1_score": round(score[chunk_rows[0][0]], 6) if chunk_rows else None,
            "n_results": len(chunk_rows),
            "timings_ms": {k: round(v, 3) for k, v in t.items()},
        }
        if c["answerable"]:
            rec["metrics"] = M.article_metrics([r[1] for r in arts], c["relevant"])
            if c["evidence"]:
                rec["metrics"].update(M.evidence_metrics([(r[1], r[7], r[8]) for r in chunk_rows[:10]], c["evidence"]))
        out.append(rec)
    return out


def summarize(per_query: list[dict]) -> dict:
    ans = [q for q in per_query if q["answerable"]]
    flat = [q["metrics"] for q in ans]
    summ = M.aggregate(flat, ART_KEYS + EV_KEYS)
    summ["unjudged@10_mean"] = M.mean([m["unjudged@10"] for m in flat])
    summ["incomplete_result_lists"] = sum(1 for m in flat if m["returned"] < 10)
    summ["zero_result_queries"] = sum(1 for q in ans if q["n_results"] == 0)
    by_type, by_module = {}, {}
    for key, bucket in (("query_type", by_type), ("module", by_module)):
        groups: dict[str, list] = {}
        for q in ans:
            groups.setdefault(q[key] or "?", []).append(q["metrics"])
        for g, ms in sorted(groups.items()):
            bucket[g] = {"n": len(ms), **{k: M.mean([m[k] for m in ms]) for k in ("hit@1", "hit@5", "mrr@10", "ndcg@10", "recall@5")}}
    summ["by_query_type"] = by_type
    summ["by_module"] = by_module
    oos = [q for q in per_query if not q["answerable"]]
    a_scores = [q["top1_score"] for q in ans if q["top1_score"] is not None]
    o_scores = [q["top1_score"] for q in oos if q["top1_score"] is not None]
    summ["out_of_scope"] = {
        "n": len(oos),
        "returned_results": sum(1 for q in oos if q["n_results"] > 0),
        "top1_score_answerable": _dist(a_scores),
        "top1_score_out_of_scope": _dist(o_scores),
        "note": "No abstention threshold implemented: nearest-neighbour search always returns its nearest chunks; "
                "these scores only illustrate overlap between answerable and out-of-scope queries.",
    }
    return summ


def _dist(xs):
    if not xs:
        return None
    return {"n": len(xs), "min": min(xs), "p25": M.percentile(xs, 25), "median": M.percentile(xs, 50),
            "p75": M.percentile(xs, 75), "max": max(xs)}


def measure_latency(conn, system: dict, cases: list[dict], searcher: Searcher | None, reps: int = 3,
                    warmup: int = 5) -> dict:
    """Steady-state end-to-end latency through the production search path (top_k=5, article level,
    with image metadata). Warm-up excluded; same query order each repetition; monotonic clock."""
    from kb.embeddings.base import parse_profile_id as _p

    kwargs = dict(top_k=5, mode=system["mode"], profile_id=system.get("profile_id"), level="article",
                  ann=system.get("ann", False), ef_search=system.get("ef_search"),
                  chunking_config_id=system.get("chunking_config_id"), with_images=True)
    qs = [c["query"] for c in cases]
    for q in qs[:warmup]:
        searcher.search(q, **kwargs)
    e2e, emb, db = [], [], []
    for _ in range(reps):
        for q in qs:
            t0 = time.perf_counter()
            r = searcher.search(q, **kwargs)
            e2e.append((time.perf_counter() - t0) * 1000)
            if "embed_ms" in r.timings_ms:
                emb.append(r.timings_ms["embed_ms"])
            db.append(r.timings_ms.get("db_vector_ms", 0) + r.timings_ms.get("db_lexical_ms", 0))
    def stats(xs):
        return {"n": len(xs), "p50": round(M.percentile(xs, 50), 3), "p95": round(M.percentile(xs, 95), 3),
                "mean": round(M.mean(xs), 3)} if xs else None
    return {"end_to_end_ms": stats(e2e), "query_embed_ms": stats(emb), "db_ms": stats(db), "reps": reps,
            "warmup_queries": warmup}


def storage_stats(conn, profile_id: str | None = None) -> dict:
    out = {
        "chunk_embeddings_total_bytes": conn.execute("SELECT pg_total_relation_size('chunk_embeddings')").fetchone()[0],
        "article_chunks_total_bytes": conn.execute("SELECT pg_total_relation_size('article_chunks')").fetchone()[0],
        "fts_gin_index_bytes": conn.execute("SELECT pg_relation_size('article_chunks_fts_idx')").fetchone()[0],
    }
    if profile_id:
        n, b, dims = conn.execute(
            "SELECT count(*), coalesce(sum(pg_column_size(embedding)),0), max(dims) FROM chunk_embeddings WHERE profile_id=%s",
            (profile_id,)).fetchone()
        out.update({"vectors": n, "vector_bytes_stored": int(b), "dimension": dims,
                    "raw_float32_bytes": n * (dims or 0) * 4})
    return out


def ingest_embedding_stats(conn, profile_id: str) -> dict | None:
    rows = conn.execute(
        "SELECT run_id, counts->'embeddings'->%s FROM ingestion_runs WHERE counts->'embeddings' ? %s ORDER BY run_id",
        (profile_id, profile_id)).fetchall()
    best = None
    for run_id, st in rows:
        if st and st.get("embedded"):
            best = {"run_id": run_id, **st}
    return best


def explain(conn, system: dict, query: str, embedder) -> str:
    qvec = embedder.embed_query(query)
    pdef = parse_profile_id(system["profile_id"])
    dim = pdef.spec.dimension
    if system.get("ann"):
        vt = sql.SQL("vector({})").format(sql.Literal(dim))
        q = sql.SQL("EXPLAIN (ANALYZE, BUFFERS) SELECT chunk_id, (embedding::{vt} <=> %(q)s::{vt}) AS d FROM chunk_embeddings "
                    "WHERE profile_id = {pid} ORDER BY embedding::{vt} <=> %(q)s::{vt} LIMIT 10").format(
            vt=vt, pid=sql.Literal(system["profile_id"]))
    else:
        q = sql.SQL("EXPLAIN (ANALYZE, BUFFERS) SELECT chunk_id, embedding <=> %(q)s AS d FROM chunk_embeddings "
                    "WHERE profile_id = %(pid)s ORDER BY d, chunk_id LIMIT 10")
    with conn.transaction():
        if system.get("ef_search"):
            conn.execute(sql.SQL("SET LOCAL hnsw.ef_search = {}").format(sql.Literal(int(system["ef_search"]))))
        if system.get("probes"):
            conn.execute(sql.SQL("SET LOCAL ivfflat.probes = {}").format(sql.Literal(int(system["probes"]))))
        rows = conn.execute(q, {"q": qvec, "pid": system["profile_id"]}).fetchall()
    return "\n".join(r[0] for r in rows)


def ann_comparison(conn, profile_id: str, cases: list[dict], embedder, *, kind: str, setting: int,
                   k: int = 10) -> dict:
    """ANN recall@k vs exact top-k on the same profile, and per-query DB latency for each."""
    dim = parse_profile_id(profile_id).spec.dimension
    vt = sql.SQL("vector({})").format(sql.Literal(dim))
    ann_sql = sql.SQL("SELECT chunk_id FROM chunk_embeddings WHERE profile_id = {pid} "
                      "ORDER BY embedding::{vt} <=> %(q)s::{vt} LIMIT %(k)s").format(vt=vt, pid=sql.Literal(profile_id))
    exact_sql = "SELECT chunk_id FROM chunk_embeddings WHERE profile_id = %(pid)s ORDER BY embedding <=> %(q)s, chunk_id LIMIT %(k)s"
    recalls, t_ann, t_exact = [], [], []
    vecs = [embedder.embed_query(c["query"]) for c in cases]
    setting_sql = sql.SQL("SET LOCAL {} = {}").format(
        sql.SQL("hnsw.ef_search" if kind == "hnsw" else "ivfflat.probes"), sql.Literal(int(setting)))
    for v in vecs[:3]:  # warm-up
        conn.execute(exact_sql, {"pid": profile_id, "q": v, "k": k}).fetchall()
    for v in vecs:
        t0 = time.perf_counter()
        exact = [r[0] for r in conn.execute(exact_sql, {"pid": profile_id, "q": v, "k": k}).fetchall()]
        t_exact.append((time.perf_counter() - t0) * 1000)
        with conn.transaction():
            conn.execute(setting_sql)
            t0 = time.perf_counter()
            ann = [r[0] for r in conn.execute(ann_sql, {"q": v, "k": k}).fetchall()]
            t_ann.append((time.perf_counter() - t0) * 1000)
        recalls.append(M.ann_recall_at_k(ann, exact, k))
    return {"profile_id": profile_id, "kind": kind, "setting": setting, "k": k, "n": len(cases),
            f"ann_recall@{k}": M.mean(recalls), "min_recall": min(recalls),
            "db_ms_ann_p50": M.percentile(t_ann, 50), "db_ms_ann_p95": M.percentile(t_ann, 95),
            "db_ms_exact_p50": M.percentile(t_exact, 50), "db_ms_exact_p95": M.percentile(t_exact, 95)}


def save_benchmark_run(conn, *, experiment: str, split: str, dataset_sha: str, corpus_sha: str, system: dict,
                       metrics: dict, timings: dict, env: dict) -> int:
    from psycopg.types.json import Jsonb

    with conn.transaction():
        return conn.execute(
            """INSERT INTO benchmark_runs (experiment, split, dataset_sha256, corpus_manifest_sha256, profile_id,
                   search_mode, config, metrics, timings, environment)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING benchmark_run_id""",
            (experiment, split, dataset_sha, corpus_sha, system.get("profile_id"),
             system["mode"] + ("-ann" if system.get("ann") else ""), Jsonb(system), Jsonb(_jsonable(metrics)),
             Jsonb(_jsonable(timings)), Jsonb(env)),
        ).fetchone()[0]


def _jsonable(x):
    return json.loads(json.dumps(x, default=lambda o: None if o != o else str(o)))


def write_jsonl(path: Path, rows: list[dict], append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def free_model(obj) -> None:
    del obj
    gc.collect()
