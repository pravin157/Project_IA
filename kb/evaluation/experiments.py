"""Experiment stages (see benchmarks/eval_v1/protocol.md for the pre-declared protocol).

A  lexical FTS baseline + every candidate model, exact vector search, common chunk config.
B  (dev) chunk-size/overlap sweep for the top model(s); heading-enrichment and hybrid RRF ablations.
C  (dev) exact vs HNSW / IVFFlat on the selected profile: ANN recall vs exact, latency, EXPLAIN plans.
D  (test, once) the locked configuration plus comparators under the locked protocol.
"""
from __future__ import annotations

import gc
import json
import logging
import re
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from kb.config import Settings
from kb.content.chunker import ChunkingConfig
from kb.content.inventory import scan
from kb.db.indexes import create_ann_index, list_ann_indexes
from kb.db.repo import ensure_profile
from kb.embeddings.base import parse_profile_id, profile_id_for
from kb.embeddings.specs import MODEL_SPECS
from kb.evaluation import metrics as M
from kb.evaluation import runner as R
from kb.evaluation.dataset import load_dataset
from kb.ingestion.pipeline import ingest
from kb.retrieval.search import Searcher
from kb.storage.provider import LocalStorageProvider

log = logging.getLogger(__name__)
DATASET_DIR_NAME = "eval_v1"


def make_config(target: int, overlap: int, enrich: bool = True) -> ChunkingConfig:
    return ChunkingConfig(target_tokens=target, overlap_tokens=overlap, min_tokens=target // 4,
                          max_header_tokens=48, max_input_tokens=256 if target <= 192 else 512,
                          enrich_header=enrich)


def parse_config_id(cfg_id: str) -> ChunkingConfig:
    """``<strategy>-v<n>-t<target>-o<overlap>[-nh]``, for example ``hc-v1-t192-o32``."""
    m = re.fullmatch(r"([a-z]+-v\d+)-t(\d+)-o(\d+)(-nh)?", cfg_id)
    if not m:
        raise ValueError(f"invalid chunking config id: {cfg_id!r}")
    return replace(make_config(int(m[2]), int(m[3]), enrich=not m[4]), version=m[1])


def embedder_factory(settings: Settings):
    from kb.embeddings.st_embedder import SentenceTransformerEmbedder

    return lambda key: SentenceTransformerEmbedder(key, settings.embedding_device, settings.embedding_batch_size)


def ensure_profiles_ingested(conn, settings: Settings, profile_ids: list[str]) -> list[dict]:
    """Run (incremental) ingestion so every profile has vectors for the published corpus."""
    cfgs = {}
    for pid in profile_ids:
        c = parse_config_id(parse_profile_id(pid).chunking_config_id)
        cfgs[c.config_id] = c
    res = ingest(conn, settings, profiles=profile_ids, embedder_factory=embedder_factory(settings),
                 chunk_configs=list(cfgs.values()))
    if res.status not in ("succeeded",):
        raise RuntimeError(f"ingestion for {profile_ids} ended with {res.status}: {res.errors[:3]}")
    return [res.counts.get("embeddings", {})]


def _dataset(settings: Settings, split: str):
    return load_dataset(settings.benchmarks_dir / DATASET_DIR_NAME, split)


def _out(settings: Settings, name: str) -> Path:
    p = settings.results_dir / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def evaluate_systems(conn, settings: Settings, systems: list[dict], split: str, experiment: str,
                     latency: bool = True) -> dict:
    cases, manifest = _dataset(settings, split)
    inv_sha = scan(settings.content_root).manifest_sha256
    if inv_sha != manifest["corpus_manifest_sha256"]:
        raise RuntimeError("corpus changed since the dataset was frozen (manifest mismatch); version the dataset")
    env = R.environment(conn)
    provider = LocalStorageProvider(settings.image_storage_root, settings.image_base_url, url_enabled=True)
    results = {"experiment": experiment, "split": split, "dataset_sha256": manifest["dataset_sha256"],
               "corpus_manifest_sha256": inv_sha, "created_at": datetime.now(timezone.utc).isoformat(),
               "environment": env, "systems": []}
    per_query_all: list[dict] = []
    # group systems by model so each model is loaded once, one at a time
    order = sorted(systems, key=lambda s: (s.get("profile_id") is not None, s.get("profile_id") or "", s["name"]))
    current_key, embedder, load_info = None, None, {}
    for system in order:
        key = parse_profile_id(system["profile_id"]).model_key if system.get("profile_id") and system["mode"] != "lexical" else None
        if key != current_key:
            embedder = None
            gc.collect()
            if key:
                rss0 = R.rss_mb()
                embedder = embedder_factory(settings)(key)
                load_info = {"model_load_seconds": round(embedder.load_seconds, 3), "rss_before_load_mb": round(rss0, 1),
                             "rss_after_load_mb": round(R.rss_mb(), 1), **{k: v for k, v in embedder.metadata().items()
                                                                          if k in ("model_id", "model_revision", "dimension", "weights_bytes", "max_seq_length")}}
                # first query after load = "cold-ish" (process warm, no OS cache control)
                t0 = time.perf_counter()
                embedder.embed_query("warm up query")
                load_info["first_query_embed_ms"] = round((time.perf_counter() - t0) * 1000, 3)
            current_key = key
        log.info("evaluating %s on %s (%d queries)", system["name"], split, len(cases))
        t0 = time.perf_counter()
        pq = R.run_system(conn, system, cases, embedder)
        wall = time.perf_counter() - t0
        for r in pq:
            r["experiment"] = experiment
        summary = R.summarize(pq)
        entry = {"system": system, "summary": summary, "eval_wall_seconds": round(wall, 2)}
        if system["mode"] != "lexical":
            entry["model"] = dict(load_info)
            entry["model"]["rss_after_eval_mb"] = round(R.rss_mb(), 1)
        if latency:
            searcher = Searcher(conn, embedder_factory=(lambda k, e=embedder: e) if embedder else None, provider=provider)
            entry["latency"] = R.measure_latency(conn, system, cases, searcher)
        if system.get("profile_id"):
            entry["storage"] = R.storage_stats(conn, system["profile_id"])
            entry["ingest_embedding"] = R.ingest_embedding_stats(conn, system["profile_id"])
            if system["mode"] == "vector" and embedder is not None:
                entry["explain_sample"] = R.explain(conn, system, cases[0]["query"], embedder)
        else:
            entry["storage"] = R.storage_stats(conn)
        entry["benchmark_run_id"] = R.save_benchmark_run(
            conn, experiment=experiment, split=split, dataset_sha=manifest["dataset_sha256"], corpus_sha=inv_sha,
            system=system, metrics=summary, timings=entry.get("latency", {}), env=env)
        results["systems"].append(entry)
        per_query_all.extend(pq)
    embedder = None
    gc.collect()
    R.write_jsonl(_out(settings, f"per_query/{experiment}.jsonl"), per_query_all)
    _out(settings, f"{experiment}.json").write_text(json.dumps(R._jsonable(results), indent=1), encoding="utf-8")
    return results


def lexical_system(cfg_id: str) -> dict:
    return {"name": f"lexical-fts[{cfg_id}]", "mode": "lexical", "chunking_config_id": cfg_id}


def vector_system(pid: str, **kw) -> dict:
    name = f"vector[{pid}]" + (f"-ann-ef{kw.get('ef_search')}" if kw.get("ann") else "")
    return {"name": name, "mode": "vector", "profile_id": pid, "chunking_config_id": parse_profile_id(pid).chunking_config_id, **kw}


def hybrid_system(pid: str, rrf_k: int = 60) -> dict:
    return {"name": f"hybrid-rrf{rrf_k}[{pid}]", "mode": "hybrid", "profile_id": pid,
            "chunking_config_id": parse_profile_id(pid).chunking_config_id, "rrf_k": rrf_k}


def stage_a(conn, settings: Settings, split: str, models: list[str], cfg: ChunkingConfig) -> dict:
    pids = [profile_id_for(m, cfg.config_id) for m in models]
    ensure_profiles_ingested(conn, settings, pids)
    systems = [lexical_system(cfg.config_id)] + [vector_system(p) for p in pids]
    return evaluate_systems(conn, settings, systems, split, f"stageA_{split}")


def select_by_rule(results: dict, primary: str = "ndcg@10") -> dict:
    """Pre-declared rule: highest dev nDCG@10 among vector systems; any system whose paired bootstrap
    difference to the best is not significant AND whose Recall@5 is within 0.05 is 'near-equivalent';
    among near-equivalent systems prefer lower p95 end-to-end latency, then smaller weights."""
    vec = [s for s in results["systems"] if s["system"]["mode"] == "vector"]
    if not vec:
        raise RuntimeError("no vector systems to select from")
    best = max(vec, key=lambda s: s["summary"][primary])
    per_query = {}
    path = Path(results.get("_per_query_path", ""))
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        r = json.loads(line)
        if r["answerable"]:
            per_query.setdefault(r["system"], {})[r["query_id"]] = r["metrics"][primary]
    near, comparisons = [], []
    for s in vec:
        name = s["system"]["name"]
        if name == best["system"]["name"]:
            near.append(s)
            continue
        qids = sorted(per_query.get(best["system"]["name"], {}))
        diff = M.paired_bootstrap_diff([per_query[best["system"]["name"]][q] for q in qids],
                                       [per_query[name][q] for q in qids]) if qids else {"significant": True}
        recall_ok = s["summary"]["recall@5"] >= best["summary"]["recall@5"] - 0.05
        comparisons.append({"vs": name, "diff_vs_best": diff, "recall5_within_0.05": recall_ok})
        if not diff["significant"] and recall_ok:
            near.append(s)
    chosen = min(near, key=lambda s: (s.get("latency", {}).get("end_to_end_ms", {}).get("p95", 1e9),
                                      s.get("model", {}).get("weights_bytes", 1e12)))
    return {"best_by_primary": best["system"]["name"], "near_equivalent": [s["system"]["name"] for s in near],
            "chosen": chosen["system"]["name"], "chosen_profile": chosen["system"]["profile_id"],
            "comparisons": comparisons, "rule": select_by_rule.__doc__.strip()}


def stage_b(conn, settings: Settings, models: list[str], configs: list[ChunkingConfig], ablation_profile: str | None) -> dict:
    pids = []
    for m in models:
        for c in configs:
            if c.target_tokens + c.max_header_tokens + 16 > MODEL_SPECS[m].max_seq_length:
                log.warning("skipping %s with %s: exceeds model context %d", m, c.config_id, MODEL_SPECS[m].max_seq_length)
                continue
            pids.append(profile_id_for(m, c.config_id))
    systems = [vector_system(p) for p in pids]
    if ablation_profile:
        pdef = parse_profile_id(ablation_profile)
        base = parse_config_id(pdef.chunking_config_id)
        nh = make_config(base.target_tokens, base.overlap_tokens, enrich=False)
        nh_pid = profile_id_for(pdef.model_key, nh.config_id)
        pids.append(nh_pid)
        systems += [vector_system(nh_pid), hybrid_system(ablation_profile), lexical_system(pdef.chunking_config_id)]
        if ablation_profile not in pids:
            pids.append(ablation_profile)
            systems.append(vector_system(ablation_profile))
    ensure_profiles_ingested(conn, settings, sorted(set(pids)))
    for c in {parse_profile_id(p).chunking_config_id for p in pids}:
        if not any(s["mode"] == "lexical" and s["chunking_config_id"] == c for s in systems):
            systems.append(lexical_system(c))
    return evaluate_systems(conn, settings, systems, "dev", "stageB_dev")


def stage_c(conn, settings: Settings, profile_id: str, split: str = "dev") -> dict:
    """HNSW and IVFFlat are measured in isolation: both would share the same expression and predicate,
    and the planner would pick only one, so IVFFlat is built and measured inside a transaction in which
    the HNSW index is dropped, and that transaction is rolled back afterwards."""
    from kb.db.indexes import drop_ann_index, index_name

    cases, manifest = _dataset(settings, split)
    emb = embedder_factory(settings)(parse_profile_id(profile_id).model_key)
    out = {"experiment": f"stageC_{split}", "profile_id": profile_id, "split": split,
           "dataset_sha256": manifest["dataset_sha256"], "created_at": datetime.now(timezone.utc).isoformat(),
           "environment": R.environment(conn), "indexes": [], "ann": [], "explain": {}}
    drop_ann_index(conn, profile_id, "ivfflat")
    drop_ann_index(conn, profile_id, "hnsw")  # rebuild so the measured build time is real
    hnsw = create_ann_index(conn, profile_id, "hnsw", m=16, ef_construction=64)
    out["indexes"].append(hnsw)
    for ef in (10, 20, 40, 100):
        out["ann"].append(R.ann_comparison(conn, profile_id, cases, emb, kind="hnsw", setting=ef))
    q = cases[0]["query"]
    out["explain"]["exact"] = R.explain(conn, vector_system(profile_id), q, emb)
    out["explain"]["hnsw_ef40"] = R.explain(conn, vector_system(profile_id, ann=True, ef_search=40), q, emb)
    out["hnsw_used_by_planner"] = index_name("hnsw", profile_id) in out["explain"]["hnsw_ef40"]
    # IVFFlat: isolated, rolled back (the HNSW index is restored by the rollback)
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL statement_timeout = 0")
        conn.execute(sql_drop(index_name("hnsw", profile_id)))
        n_rows = conn.execute("SELECT count(*) FROM chunk_embeddings WHERE profile_id = %s", (profile_id,)).fetchone()[0]
        lists = max(1, round(n_rows ** 0.5))
        dim = parse_profile_id(profile_id).spec.dimension
        t0 = time.perf_counter()
        conn.execute(sql_ivf(index_name("ivfflat", profile_id), dim, lists, profile_id))
        ivf_build = time.perf_counter() - t0
        size = conn.execute("SELECT pg_relation_size(to_regclass(%s))", (index_name("ivfflat", profile_id),)).fetchone()[0]
        out["indexes"].append({"index": index_name("ivfflat", profile_id), "kind": "ivfflat", "profile_id": profile_id,
                               "rows": n_rows, "dimension": dim, "build_seconds": round(ivf_build, 3),
                               "size_bytes": size, "params": {"lists": lists}, "note": "built in a rolled-back transaction"})
        conn.execute("ANALYZE chunk_embeddings")
        for probes in (1, 3, 10):
            out["ann"].append(R.ann_comparison(conn, profile_id, cases, emb, kind="ivfflat", setting=probes))
        out["explain"]["ivfflat_probes10"] = R.explain(conn, {**vector_system(profile_id, ann=True), "probes": 10}, q, emb)
    out["ivfflat_used_by_planner"] = index_name("ivfflat", profile_id) in out["explain"]["ivfflat_probes10"]
    out["index_list_after"] = list_ann_indexes(conn)
    emb = None
    gc.collect()
    systems = [vector_system(profile_id), vector_system(profile_id, ann=True, ef_search=40),
               vector_system(profile_id, ann=True, ef_search=100)]
    rel = evaluate_systems(conn, settings, systems, split, f"stageC_{split}_relevance", latency=True)
    out["relevance"] = [{"system": s["system"]["name"], "ndcg@10": s["summary"]["ndcg@10"],
                         "recall@5": s["summary"]["recall@5"], "hit@1": s["summary"]["hit@1"],
                         "latency": s.get("latency")} for s in rel["systems"]]
    _out(settings, f"stageC_{split}.json").write_text(json.dumps(R._jsonable(out), indent=1), encoding="utf-8")
    return out


def sql_drop(name: str):
    from psycopg import sql

    return sql.SQL("DROP INDEX IF EXISTS {}").format(sql.Identifier(name))


def sql_ivf(name: str, dim: int, lists: int, profile_id: str):
    from psycopg import sql

    return sql.SQL("CREATE INDEX {} ON chunk_embeddings USING ivfflat ((embedding::vector({})) vector_cosine_ops) "
                   "WITH (lists = {}) WHERE profile_id = {}").format(
        sql.Identifier(name), sql.Literal(int(dim)), sql.Literal(int(lists)), sql.Literal(profile_id))


def stage_d(conn, settings: Settings, locked_path: Path) -> dict:
    locked = json.loads(locked_path.read_text(encoding="utf-8"))
    target = _out(settings, "stageD_test.json")
    if target.exists():
        raise RuntimeError("stageD_test.json already exists: the held-out test is run once. Version a new experiment instead.")
    systems = [locked["selected_system"]] + locked.get("comparators", [])
    res = evaluate_systems(conn, settings, systems, "test", "stageD_test")
    res["locked_config"] = locked
    target.write_text(json.dumps(R._jsonable(res), indent=1), encoding="utf-8")
    return res


def lock_config(settings: Settings, out_path: Path) -> dict:
    """Derive the locked configuration from DEV results only (Stage A/B selection + Stage C rule)."""
    if out_path.exists():
        raise RuntimeError(f"{out_path} already exists; locked configs are not overwritten")
    rd = settings.results_dir
    sel_b = json.loads((rd / "stageB_dev_selection.json").read_text(encoding="utf-8"))
    sel_a = json.loads((rd / "stageA_dev_selection.json").read_text(encoding="utf-8"))
    c = json.loads((rd / "stageC_dev.json").read_text(encoding="utf-8"))
    pid = sel_b["chosen_profile"]
    if c["profile_id"] != pid:
        raise RuntimeError("Stage C was run on a different profile than the Stage B choice")
    hnsw40 = next(a for a in c["ann"] if a["kind"] == "hnsw" and a["setting"] == 40)
    use_ann = hnsw40["ann_recall@10"] >= 0.98 and hnsw40["db_ms_ann_p50"] < hnsw40["db_ms_exact_p50"]
    selected = vector_system(pid, ann=True, ef_search=40) if use_ann else vector_system(pid)
    cfg = parse_profile_id(pid).chunking_config_id
    comparators = [lexical_system(cfg), hybrid_system(pid)]
    if use_ann:
        comparators.append(vector_system(pid))
    stage_a_pids = [s.split("[", 1)[1].rstrip("]") for s in sel_a["near_equivalent"]]
    best_b = sel_b["best_by_primary"].split("[", 1)[1].rstrip("]")
    for other in sorted(set(stage_a_pids + [best_b])):
        if other != pid:
            comparators.append(vector_system(other))
    locked = {
        "locked_at": datetime.now(timezone.utc).isoformat(),
        "selected_system": selected,
        "comparators": comparators,
        "decided_from": {"stageA_dev_selection": sel_a["chosen"], "stageB_dev_selection": sel_b["chosen"],
                         "stageC_hnsw_ef40": hnsw40, "use_ann": use_ann,
                         "ann_rule": "HNSW only if ANN recall@10 >= 0.98 vs exact AND lower DB p50 latency on dev"},
        "note": "Derived mechanically from dev results; the test split had not been evaluated when this was written.",
    }
    out_path.write_text(json.dumps(locked, indent=1), encoding="utf-8")
    return locked
