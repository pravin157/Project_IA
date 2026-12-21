"""IntoAEC knowledge-base CLI.  Run `python -m kb.cli --help`."""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from kb.config import load_settings, redact_dsn, setup_logging

log = logging.getLogger("kb.cli")


def _print(obj) -> None:
    print(json.dumps(obj, indent=1, ensure_ascii=False, default=str))


def _conn(settings, test=False):
    from kb.db.connection import connect

    return connect(settings.test_database_url if test else settings.database_url, autocommit=True)


def _models(arg: str | None) -> list[str]:
    from kb.embeddings.specs import MODEL_SPECS

    keys = [m.strip() for m in (arg or ",".join(MODEL_SPECS)).split(",") if m.strip()]
    bad = [k for k in keys if k not in MODEL_SPECS]
    if bad:
        raise SystemExit(f"unknown model key(s) {bad}; choose from {list(MODEL_SPECS)}")
    return keys


def _configs(arg: str | None):
    from kb.evaluation.experiments import make_config

    out = []
    for item in (arg or "192:32").split(","):
        t, _, o = item.partition(":")
        out.append(make_config(int(t), int(o or 0)))
    return out


def cmd_inspect(a, s):
    from kb.content.inventory import scan

    inv = scan(s.content_root)
    audit = inv.audit()
    if not a.full:
        audit.pop("articles_per_category", None)
    if a.manifest:
        out = s.results_dir / "corpus_manifest.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        from kb.content.inventory import manifest_json

        out.write_text(manifest_json(inv), encoding="utf-8")
        audit["manifest_written"] = str(out.relative_to(s.results_dir.parent))
    _print(audit)


def cmd_db_check(a, s):
    from kb.db.connection import connect, server_info

    out = {"database_url": redact_dsn(s.database_url)}
    conn = connect(s.database_url, autocommit=True)
    out.update(server_info(conn))
    out["tables"] = [r[0] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1").fetchall()]
    out["role"] = dict(zip(("superuser", "createdb", "createrole"), conn.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user").fetchone()))
    # sanity: nearest-neighbour with a known vector inside a rolled-back transaction (test-owned temp table)
    with conn.transaction(force_rollback=True):
        conn.execute("CREATE TEMP TABLE kb_nn_check (id int, label text, v vector(3)) ON COMMIT DROP")
        conn.execute("INSERT INTO kb_nn_check VALUES (1,'x-axis','[1,0,0]'),(2,'y-axis','[0,1,0]'),"
                     "(3,'près-de-x ✓','[0.9,0.1,0]')")
        rows = conn.execute("SELECT label, round((v <=> '[1,0.05,0]')::numeric, 4) FROM kb_nn_check "
                            "ORDER BY v <=> '[1,0.05,0]' LIMIT 3").fetchall()
    out["nn_sanity"] = {"ranking": rows, "ok": [r[0] for r in rows] == ["x-axis", "près-de-x ✓", "y-axis"]}
    _print(out)


def cmd_bootstrap(a, s):
    from kb.db.bootstrap import bootstrap

    _print(bootstrap(s, rotate_password=a.rotate_app_password))


def cmd_migrate(a, s):
    from kb.db.migrate import migrate

    conn = _conn(s, test=a.test)
    _print({"database": conn.info.dbname, "applied": migrate(conn)})


def cmd_ingest(a, s):
    from kb.embeddings.base import profile_id_for
    from kb.evaluation.experiments import embedder_factory, parse_config_id
    from kb.ingestion.pipeline import ingest

    cfgs = _configs(a.chunks)
    profiles = list(a.profile or [])
    if not profiles and not a.no_embed:
        profiles = [profile_id_for(m, c.config_id) for m in _models(a.models) for c in cfgs]
    for p in profiles:
        from kb.embeddings.base import parse_profile_id

        c = parse_config_id(parse_profile_id(p).chunking_config_id)
        if c.config_id not in {x.config_id for x in cfgs}:
            cfgs.append(c)
    conn = _conn(s)
    res = ingest(conn, s, profiles=profiles, embedder_factory=embedder_factory(s), chunk_configs=cfgs,
                 fetch_images=not a.no_fetch_images, deactivate_missing=a.deactivate_missing, dry_run=a.dry_run)
    _print({"run_id": res.run_id, "status": res.status, "counts": res.counts, "errors": res.errors[:20],
            "timings": res.timings})
    if res.status in ("failed",):
        sys.exit(1)


def cmd_search(a, s):
    from kb.db.repo import active_profile
    from kb.evaluation.experiments import embedder_factory
    from kb.retrieval.search import Searcher, SearchError
    from kb.storage.provider import LocalStorageProvider

    conn = _conn(s)
    profile = a.profile or s.active_profile or active_profile(conn)
    if a.mode != "lexical" and not profile:
        raise SystemExit("no profile given and no active profile; run activate-profile or pass --profile")
    provider = LocalStorageProvider(s.image_storage_root, s.image_base_url, url_enabled=True)
    searcher = Searcher(conn, embedder_factory=embedder_factory(s), provider=provider)
    try:
        res = searcher.search(a.query, top_k=a.top_k, profile_id=profile, mode=a.mode,
                              categories=a.category or None, level=a.level, ann=a.ann, ef_search=a.ef_search,
                              chunking_config_id=a.chunking_config)
    except SearchError as exc:
        raise SystemExit(f"search error: {exc}")
    if a.json:
        _print(res.to_dict())
        return
    print(f"query: {res.query!r}  mode={res.mode} profile={res.profile_id} timings_ms={res.timings_ms}")
    if not res.hits:
        print("no results")
    for h in res.hits:
        print(f"\n#{h.rank} [{h.score:.4f}] {h.title}  ({h.category})  article_id={h.article_id}")
        print(f"   section: {' > '.join(h.heading_path)}   chunk={h.chunk_id}")
        print(f"   source:  {h.source_url}")
        ev = " ".join(h.evidence.split())
        print(f"   evidence: {ev[:300]}{'…' if len(ev) > 300 else ''}")
        for im in h.images[:3]:
            print(f"   image #{im.ordinal}: {im.storage_key} exists={im.file_exists} url={im.local_url}")
        if len(h.images) > 3:
            print(f"   (+{len(h.images) - 3} more images)")


def cmd_activate(a, s):
    from kb.db.repo import activate_profile

    _print(activate_profile(_conn(s), a.profile, allow_replace=a.replace))


def cmd_build_eval(a, s):
    from kb.content.inventory import scan
    from kb.evaluation.dataset import build, load_source, write

    d = s.benchmarks_dir / "eval_v1"
    cases, man = build(load_source(d / "queries_source.jsonl"), scan(s.content_root))
    if (d / "manifest.json").exists() and not a.force:
        old = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        if old["dataset_sha256"] != man["dataset_sha256"]:
            raise SystemExit("dataset differs from the frozen eval_v1; create eval_v2 instead of overwriting (or --force)")
    write(cases, man, d)
    _print(man)


def cmd_benchmark(a, s):
    from kb.evaluation import experiments as X

    conn = _conn(s)
    if a.stage == "A":
        res = X.stage_a(conn, s, a.split, _models(a.models), _configs(a.chunks)[0])
        res["_per_query_path"] = str(s.results_dir / f"per_query/stageA_{a.split}.jsonl")
        if a.split == "dev":
            sel = X.select_by_rule(res)
            (s.results_dir / "stageA_dev_selection.json").write_text(json.dumps(sel, indent=1), encoding="utf-8")
            _print(sel)
    elif a.stage == "B":
        res = X.stage_b(conn, s, _models(a.models), _configs(a.chunks), a.ablation_profile)
        res["_per_query_path"] = str(s.results_dir / "per_query/stageB_dev.jsonl")
        sel = X.select_by_rule(res)
        (s.results_dir / "stageB_dev_selection.json").write_text(json.dumps(sel, indent=1), encoding="utf-8")
        _print(sel)
    elif a.stage == "C":
        res = X.stage_c(conn, s, a.profile, a.split)
        _print({"ann": res["ann"], "indexes": res["indexes"], "relevance": res["relevance"]})
    elif a.stage == "D":
        res = X.stage_d(conn, s, Path(a.locked_config))
    from kb.evaluation.report import write_report

    write_report(s)
    if a.stage in ("A", "D"):
        _print([{"system": x["system"]["name"], "ndcg@10": round(x["summary"]["ndcg@10"], 4),
                 "recall@5": round(x["summary"]["recall@5"], 4), "hit@1": round(x["summary"]["hit@1"], 4),
                 "mrr@10": round(x["summary"]["mrr@10"], 4),
                 "p95_ms": (x.get("latency") or {}).get("end_to_end_ms", {}).get("p95")} for x in res["systems"]])


def cmd_lock(a, s):
    from kb.evaluation.experiments import lock_config

    _print(lock_config(s, Path(a.out)))


def cmd_report(a, s):
    from kb.evaluation.report import write_report

    _print(write_report(s))


def cmd_index(a, s):
    from kb.db import indexes as I

    conn = _conn(s)
    if a.action == "create":
        _print(I.create_ann_index(conn, a.profile, a.kind))
    elif a.action == "drop":
        I.drop_ann_index(conn, a.profile, a.kind)
        _print({"dropped": I.index_name(a.kind, a.profile)})
    else:
        _print(I.list_ann_indexes(conn))


def cmd_verify(a, s):
    from kb.db.repo import active_profile
    from kb.storage.provider import LocalStorageProvider

    conn = _conn(s)
    q = lambda sql, *p: conn.execute(sql, p).fetchall()
    provider = LocalStorageProvider(s.image_storage_root, s.image_base_url, url_enabled=True)
    assets = q("SELECT sha256, storage_key, bytes FROM image_assets")
    missing = [k for sha, k, _ in assets if not provider.verify(k, sha)] if a.hash_files else \
        [k for _, k, _ in assets if not provider.exists(k)]
    out = {
        "active_profile": active_profile(conn),
        "articles": q("SELECT count(*) FILTER (WHERE is_active), count(*) FILTER (WHERE current_revision_id IS NULL), "
                      "count(*) FROM articles")[0],
        "articles_cols": ["active", "unpublished", "total"],
        "revisions": q("SELECT count(*) FROM article_revisions")[0][0],
        "chunks_by_config": q("SELECT chunking_config_id, count(*), min(token_count), max(token_count), "
                              "max(embed_token_count) FROM article_chunks GROUP BY 1 ORDER BY 1"),
        "published_chunks_by_config": q("SELECT chunking_config_id, count(*) FROM published_chunks GROUP BY 1 ORDER BY 1"),
        "vectors_by_profile": q("SELECT e.profile_id, p.model_id, p.dimension, count(*), min(vector_dims(e.embedding)), "
                                "max(vector_dims(e.embedding)), round(min(vector_norm(e.embedding))::numeric, 4), "
                                "round(max(vector_norm(e.embedding))::numeric, 4), p.is_active "
                                "FROM chunk_embeddings e JOIN embedding_profiles p USING (profile_id) "
                                "GROUP BY 1,2,3,9 ORDER BY 1"),
        "vectors_cols": ["profile", "model", "dim", "count", "min_dims", "max_dims", "min_norm", "max_norm", "active"],
        "published_chunks_missing_vectors": q(
            "SELECT p.profile_id, count(*) FROM embedding_profiles p JOIN published_chunks c "
            "ON c.chunking_config_id = p.chunking_config_id LEFT JOIN chunk_embeddings e "
            "ON e.chunk_id = c.chunk_id AND e.profile_id = p.profile_id WHERE e.chunk_id IS NULL GROUP BY 1"),
        "duplicate_check": {
            "duplicate_revisions": q("SELECT count(*) FROM (SELECT article_id, content_sha256 FROM article_revisions "
                                     "GROUP BY 1,2 HAVING count(*)>1) x")[0][0],
            "duplicate_embedding_rows": q("SELECT count(*) FROM (SELECT profile_id, chunk_id FROM chunk_embeddings "
                                          "GROUP BY 1,2 HAVING count(*)>1) x")[0][0],
        },
        "image_assets": len(assets),
        "image_asset_bytes": sum(b for *_, b in assets),
        "image_files_missing_or_bad": len(missing),
        "image_refs_by_status": q("SELECT status, count(*) FROM article_image_refs GROUP BY 1 ORDER BY 1"),
        "image_refs_published": q("SELECT count(*) FROM article_image_refs r JOIN articles a ON "
                                  "a.current_revision_id = r.revision_id")[0][0],
        "image_failures_sample": q("SELECT article_id, ordinal, failure_reason FROM article_image_refs WHERE status <> "
                                   "'stored' ORDER BY 1,2 LIMIT 10"),
        "ingestion_runs": q("SELECT run_id, status, started_at::text, finished_at::text FROM ingestion_runs "
                            "ORDER BY run_id DESC LIMIT 5"),
        "table_sizes": q("SELECT relname, pg_size_pretty(pg_total_relation_size(oid)) FROM pg_class WHERE relkind='r' "
                         "AND relnamespace='public'::regnamespace ORDER BY pg_total_relation_size(oid) DESC LIMIT 8"),
    }
    _print(out)


def cmd_serve(a, s):
    from kb.server import serve
    from kb.storage.provider import LocalStorageProvider

    httpd = serve(LocalStorageProvider(s.image_storage_root), a.host, a.port)
    print(f"serving images on http://{a.host}:{a.port}/images/<ab>/<sha256>.<ext>  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def cmd_sync(a, s):
    from kb.service import SyncJobs

    if a.dry_run:
        from kb.sync.freshdesk import sync

        res = sync(s.content_root, s.sync_archive_root, s.freshdesk_portal, dry_run=True,
                   progress=lambda **kw: print(kw.get("message", ""), flush=True) if kw.get("phase") != "articles"
                   or kw.get("done", 0) % 50 == 0 else None)
        _print({"status": res.status, "counts": res.counts, "remote_articles": res.remote_articles,
                "complete_crawl": res.complete_crawl, "errors": res.errors[:20],
                "changes": [f"{c.kind}: {c.title} ({c.article_id})" for c in res.changes][:100]})
        return
    jobs = SyncJobs(s, None)
    jobs.start(dry_run=False)
    last = None
    while jobs.status()["running"]:
        job = jobs.status()["job"] or {}
        if job.get("message") != last:
            last = job.get("message")
            print(last, flush=True)
        time.sleep(1)
    res = jobs.status()["last"]
    _print(res)
    if res.get("status") == "failed":
        sys.exit(1)


def _result_table(s, name: str) -> None:
    print((s.results_dir / f"{name}.md").read_text(encoding="utf-8"))


def cmd_evaluate(a, s):
    from kb.evaluation import studies as T

    if a.uploads:
        T.evaluate_uploads(s)
        _result_table(s, "retrieval_uploads")
        return
    res = T.evaluate_current(_conn(s), s, save_baseline=a.save_baseline, check=a.check)
    _result_table(s, "retrieval_current")
    for r in res.get("regressions", []):
        print(f"REGRESSION {r['metric']}: {r['now']:.3f}, was {r['saved']:.3f} (allowed drop {r['allowed_drop']})")
    if res.get("regressions"):
        sys.exit(1)


def cmd_compare_chunking(a, s):
    from kb.evaluation import studies as T

    wanted = tuple(c.strip() for c in a.configs.split(",")) if a.configs else T.CHUNKINGS
    T.compare_chunking(s, wanted, progress=lambda m: print(m, flush=True))
    _result_table(s, "chunking_comparison")


def cmd_compare_embeddings(a, s):
    from kb.embeddings.specs import MODEL_SPECS
    from kb.evaluation import studies as T

    keys = [k.strip() for k in a.models.split(",") if k.strip()]
    if bad := [k for k in keys if k not in MODEL_SPECS]:
        raise SystemExit(f"unknown model key(s) {bad}; choose from {[*MODEL_SPECS]}")
    T.compare_embeddings(s, keys)
    _result_table(s, "embedding_comparison")


def cmd_serve_api(a, s):
    from kb.service import build_server

    print("loading the search model and connecting to PostgreSQL...", flush=True)
    httpd = build_server(s, a.host, a.port)
    print(f"KB service on http://{a.host}:{httpd.server_address[1]}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def cmd_service_token(a, s):
    from kb.config import ENV_FILE, PROJECT_ROOT
    from kb.service import write_service_token

    _print(write_service_token(ENV_FILE, None if a.no_site else PROJECT_ROOT / ".env.local"))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="python -m kb.cli", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("inspect", help="audit the approved Markdown corpus (no DB needed)")
    sp.add_argument("--full", action="store_true", help="include per-category counts")
    sp.add_argument("--manifest", action="store_true", help="write results/corpus_manifest.json")
    sp.set_defaults(fn=cmd_inspect)
    sub.add_parser("db-check", help="verify DB connection, pgvector and a nearest-neighbour sanity query").set_defaults(fn=cmd_db_check)
    sp = sub.add_parser("bootstrap-db", help="ONE-TIME privileged setup (KB_ADMIN_DATABASE_URL)")
    sp.add_argument("--rotate-app-password", action="store_true", help="generate a new app-role password into .env.kb")
    sp.set_defaults(fn=cmd_bootstrap)
    sp = sub.add_parser("migrate", help="apply tracked SQL migrations")
    sp.add_argument("--test", action="store_true", help="migrate the isolated test database")
    sp.set_defaults(fn=cmd_migrate)
    sp = sub.add_parser("ingest", help="incremental ingestion (+ embeddings) and publish")
    sp.add_argument("--profile", action="append", help="profile id (repeatable); default = --models x --chunks")
    sp.add_argument("--models", help="comma list of model keys: minilm,bge-small,e5-base")
    sp.add_argument("--chunks", help="comma list of target:overlap, default 192:32")
    sp.add_argument("--no-embed", action="store_true", help="chunks/images only")
    sp.add_argument("--no-fetch-images", action="store_true")
    sp.add_argument("--deactivate-missing", action="store_true", help="soft-deactivate articles removed from the source")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_ingest)
    sp = sub.add_parser("search", help="search the published index")
    sp.add_argument("--query", "-q", required=True)
    sp.add_argument("--top-k", type=int, default=5)
    sp.add_argument("--profile")
    sp.add_argument("--mode", choices=["vector", "lexical", "hybrid"], default="vector")
    sp.add_argument("--category", action="append")
    sp.add_argument("--level", choices=["article", "chunk"], default="article")
    sp.add_argument("--ann", action="store_true", help="use the profile's HNSW index")
    sp.add_argument("--ef-search", type=int)
    sp.add_argument("--chunking-config")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_search)
    sp = sub.add_parser("activate-profile", help="set the production search profile")
    sp.add_argument("--profile", required=True)
    sp.add_argument("--replace", action="store_true", help="switch from another active profile (kept, not deleted)")
    sp.set_defaults(fn=cmd_activate)
    sp = sub.add_parser("build-eval", help="verify and freeze benchmarks/eval_v1")
    sp.add_argument("--force", action="store_true")
    sp.set_defaults(fn=cmd_build_eval)
    sp = sub.add_parser("benchmark", help="run an experiment stage against pgvector")
    sp.add_argument("--stage", choices=list("ABCD"), required=True)
    sp.add_argument("--split", choices=["dev", "test"], default="dev")
    sp.add_argument("--models")
    sp.add_argument("--chunks")
    sp.add_argument("--ablation-profile")
    sp.add_argument("--profile")
    sp.add_argument("--locked-config", default="benchmarks/locked_config.json")
    sp.set_defaults(fn=cmd_benchmark)
    sp = sub.add_parser("evaluate", help="measure the accuracy of the current index on the dev questions (read-only)")
    sp.add_argument("--uploads", action="store_true", help="instead: synthetic uploads in every file format")
    sp.add_argument("--save-baseline", action="store_true", help="write benchmarks/retrieval_baseline.json")
    sp.add_argument("--check", action="store_true", help="exit with 1 when accuracy fell below the saved baseline")
    sp.set_defaults(fn=cmd_evaluate)
    sp = sub.add_parser("compare-chunking", help="compare chunking strategies in memory")
    sp.add_argument("--configs", help="comma list of config ids, baseline first; default: all strategies")
    sp.set_defaults(fn=cmd_compare_chunking)
    sp = sub.add_parser("compare-embeddings", help="compare embedding models with MiniLM in memory")
    sp.add_argument("--models", default="bge-small", help="comma list of model keys")
    sp.set_defaults(fn=cmd_compare_embeddings)
    sp = sub.add_parser("lock-config", help="write benchmarks/locked_config.json from dev results only")
    sp.add_argument("--out", default="benchmarks/locked_config.json")
    sp.set_defaults(fn=cmd_lock)
    sub.add_parser("report", help="regenerate results/benchmark_summary.md").set_defaults(fn=cmd_report)
    sp = sub.add_parser("index", help="manage per-profile ANN indexes")
    sp.add_argument("action", choices=["create", "drop", "list"])
    sp.add_argument("--profile")
    sp.add_argument("--kind", choices=["hnsw", "ivfflat"], default="hnsw")
    sp.set_defaults(fn=cmd_index)
    sp = sub.add_parser("verify", help="SQL proof of stored articles/chunks/vectors/images")
    sp.add_argument("--hash-files", action="store_true", help="re-hash every image file")
    sp.set_defaults(fn=cmd_verify)
    sp = sub.add_parser("serve", help="serve local images on 127.0.0.1")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8000)
    sp.set_defaults(fn=cmd_serve)
    sp = sub.add_parser("sync-freshdesk", help="pull new/changed articles from the public Freshdesk portal, then re-index")
    sp.add_argument("--dry-run", action="store_true", help="report what would change; write nothing")
    sp.set_defaults(fn=cmd_sync)
    sp = sub.add_parser("serve-api", help="loopback search + sync service for the website")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=None, help="default KB_SERVICE_PORT or 8765")
    sp.set_defaults(fn=cmd_serve_api)
    sp = sub.add_parser("service-token", help="create KB_SERVICE_TOKEN in .env.kb and .env.local (never printed)")
    sp.add_argument("--no-site", action="store_true", help="do not write .env.local")
    sp.set_defaults(fn=cmd_service_token)
    a = p.parse_args(argv)
    s = load_settings()
    setup_logging(s.log_level)
    a.fn(a, s)


if __name__ == "__main__":
    main()
