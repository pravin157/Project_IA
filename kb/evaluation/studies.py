"""Repeatable retrieval evaluations on the articles as they are now (docs/knowledge-base.md, section 9).

* ``evaluate_current``     accuracy of the live index (read-only) on the dev questions, with a regression check
* ``evaluate_uploads``     can answers in uploaded PDF, scan, Word, CSV and Excel files be found?
* ``compare_chunking``     chunking strategies with one embedding model
* ``compare_embeddings``   embedding models with one chunking strategy

All but the first work in memory (``offline.py``) and never write to a database. Only the dev split is
used: the test split was spent once, by design. The questions and labels were written by an LLM and have
not been reviewed by a person, so scores rank options; they do not prove real-world accuracy.
"""
from __future__ import annotations

import json
import logging
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from kb.config import Settings
from kb.content.chunker import ChunkingConfig
from kb.content.inventory import Inventory, scan
from kb.content.parser import parse_article
from kb.embeddings.specs import MODEL_SPECS
from kb.evaluation import metrics as M
from kb.evaluation import runner as R
from kb.evaluation.dataset import load_dataset
from kb.evaluation.experiments import embedder_factory, lexical_system, parse_config_id, vector_system
from kb.evaluation.offline import COMPARE_KEYS, OfflineIndex, VectorCache, chunk_files, add_budget_metric, compare, refresh_cases, typo
from kb.evaluation.upload_set import cases_for, load_documents, to_article

log = logging.getLogger(__name__)
BASELINE_CONFIG = "hc-v1-t192-o32"
CHUNKINGS = (BASELINE_CONFIG, "hc-v1-t192-o0", "hc-v1-t128-o16", "hc-v1-t96-o16", "section-v1-t192-o0", "para-v1-t192-o32",
             "fixed-v1-t192-o32", "fixed-v1-t96-o16", "sentence-v1-t64-o16", "semantic-v1-t192-o0")
BUDGET = "evidence_full@1000t"
SUMMARY_KEYS = ("ndcg@10", "recall@5", "hit@1", "hit@5", "mrr@10", "evidence_hit@1", "evidence_hit@5")
# Allowed drop against the saved baseline before ``evaluate --check`` fails.
TOLERANCE = {"ndcg@10": 0.02, "recall@5": 0.03, "evidence_hit@5": 0.04}
LABEL_NOTE = "Questions and relevance labels are synthetic (written by an LLM) and not human-reviewed."


# ------------------------------------------------------------------------------------------ helpers
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dev_cases(settings: Settings, inv: Inventory) -> tuple[list[dict], dict]:
    cases, manifest = load_dataset(settings.benchmarks_dir / "eval_v1", "dev")
    cases, labels = refresh_cases(cases, inv)
    labels["dataset_sha256"] = manifest["dataset_sha256"]
    labels["corpus_changed_since_labelling"] = manifest["corpus_manifest_sha256"] != inv.manifest_sha256
    return cases, labels


def _upload_articles(settings: Settings, folder: Path) -> dict[tuple[str, str], tuple]:
    """(document id, format) -> (article, cases, extractor output)"""
    out = {}
    for doc in load_documents(settings.benchmarks_dir)["documents"]:
        for fmt in doc["formats"]:
            article, found = to_article(doc, fmt, folder)
            out[doc["id"], fmt] = (article, cases_for(doc, fmt, article), found)
    return out


def _first_format(uploads: dict) -> list[tuple]:
    seen: dict[str, tuple] = {}
    for (doc, _), item in uploads.items():
        seen.setdefault(doc, item)
    return list(seen.values())


def _count_missing_evidence(rows: list[dict], cases: list[dict]) -> list[dict]:
    """An answer that extraction lost counts as not found instead of being left out of the average."""
    lost = {c["query_id"] for c in cases if not c["evidence"]}
    for r in rows:
        if r["query_id"] in lost:
            r["metrics"].update({k: 0.0 for k in R.EV_KEYS})
    return rows


def _short(summary: dict) -> dict:
    return {"n": summary["n"], **{k: summary[k] for k in SUMMARY_KEYS},
            **{f"{k}_ci95": summary[f"{k}_ci95"] for k in ("ndcg@10", "evidence_hit@5") if f"{k}_ci95" in summary}}


def _write(settings: Settings, name: str, result: dict, lines: list[str], rows: list[dict] | None = None) -> None:
    settings.results_dir.mkdir(parents=True, exist_ok=True)
    (settings.results_dir / f"{name}.json").write_text(json.dumps(R._jsonable(result), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (settings.results_dir / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if rows is not None:
        R.write_jsonl(settings.results_dir / "per_query" / f"{name}.jsonl", rows)


def _n(x) -> str:
    return "–" if x is None else f"{x:.3f}"


def _row(name: str, s: dict, *more) -> str:
    cells = [name, str(s["n"]), *(_n(s[k]) for k in SUMMARY_KEYS), *map(str, more)]
    return "| " + " | ".join(cells) + " |"


def _head(*more: str) -> list[str]:
    names = ["", "n", "nDCG@10", "Recall@5", "Hit@1", "Hit@5", "MRR@10", "Evidence@1", "Evidence@5", *more]
    return ["| " + " | ".join(names) + " |", "|" + "---|" * len(names)]


def _difference(d: dict | None) -> str:
    if not d:
        return "–"
    lo, hi = d["ci95"]
    return f"{d['mean_diff']:+.3f} [{lo:+.3f}, {hi:+.3f}]" + (" *" if d["significant"] else "")


def _label_lines(labels: dict) -> list[str]:
    return [f"Labels: {labels['used']} of {labels['queries']} dev questions usable, {labels['evidence_spans_found']} of "
            f"{labels['evidence_spans']} answer passages still found in the current articles. {LABEL_NOTE}"]


# ------------------------------------------------------------------------------------- live accuracy
def evaluate_current(conn, settings: Settings, *, factory=None, save_baseline: bool = False, check: bool = False) -> dict:
    """Score the index that search uses right now. The connection is switched to read-only first."""
    from kb.db.repo import active_profile
    from kb.embeddings.base import parse_profile_id
    from kb.service import ANN, EF_SEARCH

    conn.execute("SET default_transaction_read_only = on")
    profile = settings.active_profile or active_profile(conn)
    if not profile:
        raise SystemExit("no active profile: run `python -m kb.cli activate-profile --profile <id>` first")
    pdef = parse_profile_id(profile)
    inv = scan(settings.content_root)
    cases, labels = _dev_cases(settings, inv)
    indexed = {r[0] for r in conn.execute("SELECT DISTINCT article_id FROM published_chunks WHERE chunking_config_id = %s",
                                          (pdef.chunking_config_id,)).fetchall()}
    files = {f.article_id for f in inv.files}
    embedder = (factory or embedder_factory(settings))(pdef.model_key)
    production = {**vector_system(profile, ann=ANN, ef_search=EF_SEARCH), "name": "search as deployed"}
    misspelt = [{**c, "query": typo(c["query"])} for c in cases]
    runs = [(production, cases), ({**vector_system(profile), "name": "exact vector search"}, cases),
            ({**lexical_system(pdef.chunking_config_id), "name": "keyword search (baseline)"}, cases),
            ({**production, "name": "search as deployed, misspelt questions"}, misspelt)]
    rows, systems = [], []
    for system, questions in runs:
        scored = R.run_system(conn, system, questions, embedder)
        rows += scored
        systems.append({"name": system["name"], "summary": R.summarize(scored)})
    first = [r for r in rows if r["system"] == production["name"]]
    times = [sum(r["timings_ms"].values()) for r in first[5:]]
    result = {"created_at": _now(), "profile_id": profile, "split": "dev", "labels": labels, "articles": len(files),
              "index_matches_content": {"missing_from_index": sorted(files - indexed), "only_in_index": sorted(indexed - files)},
              "search_ms": {"p50": M.percentile(times, 50), "p95": M.percentile(times, 95)},
              "systems": systems,
              "not_in_top_5": [{"query": r["query"], "type": r["query_type"], "got": [a["title"] for a in r["top_articles"][:3]]}
                               for r in first if r["answerable"] and not r["metrics"]["hit@5"]]}
    now = systems[0]["summary"]
    baseline_file = settings.benchmarks_dir / "retrieval_baseline.json"
    if check:
        if not baseline_file.is_file():
            raise SystemExit("no saved baseline: run `python -m kb.cli evaluate --save-baseline` first")
        saved = json.loads(baseline_file.read_text(encoding="utf-8"))
        result["regressions"] = [{"metric": k, "saved": saved["metrics"][k], "now": now[k], "allowed_drop": drop}
                                 for k, drop in TOLERANCE.items() if now[k] < saved["metrics"][k] - drop]
    if save_baseline:
        baseline_file.write_text(json.dumps({"created_at": result["created_at"], "profile_id": profile, "n": now["n"],
                                             "metrics": {k: round(now[k], 4) for k in SUMMARY_KEYS}, "note": LABEL_NOTE}, indent=1) + "\n",
                                 encoding="utf-8")
    lines = [f"# Retrieval accuracy of the current index ({result['created_at'][:10]})", "",
             f"Profile `{profile}`, {len(files)} articles, dev split. Search time p50 {result['search_ms']['p50']:.0f} ms, p95 "
             f"{result['search_ms']['p95']:.0f} ms (embedding and database, without HTTP).", "", *_label_lines(labels), "", *_head(),
             *(_row(s["name"], s["summary"]) for s in systems), "", "By question type (search as deployed):", "",
             "| Type | n | Hit@1 | Hit@5 | nDCG@10 |", "|---|---|---|---|---|",
             *(f"| {t} | {v['n']} | {_n(v['hit@1'])} | {_n(v['hit@5'])} | {_n(v['ndcg@10'])} |" for t, v in now["by_query_type"].items()),
             "", f"Questions without a right article in the top 5: {len(result['not_in_top_5'])}", "",
             *(f"- {m['query']} → {'; '.join(m['got'])}" for m in result["not_in_top_5"])]
    _write(settings, "retrieval_current", result, lines, rows)
    return result


# ------------------------------------------------------------------------------------------ uploads
def _word_accuracy(expected: str, got: str) -> float:
    """Share of the source words that were read correctly, in order."""
    from difflib import SequenceMatcher

    a, b = (re.findall(r"\w+", t.lower()) for t in (expected, got))
    return sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()) / len(a)


def _source_text(doc: dict) -> str:
    out = []
    for kind, value in doc["body"]:
        out += [value] if isinstance(value, str) else [" ".join(v) if isinstance(v, list) else v for v in value]
    return " ".join(out)


def evaluate_uploads(settings: Settings, *, factory=None, counter=None, files=None) -> dict:
    """Every synthetic document, in every format, searched together with the real articles."""
    from kb.content.tokens import reference_counter

    counter = counter or reference_counter()
    cfg = parse_config_id(BASELINE_CONFIG)
    files = scan(settings.content_root).files if files is None else files
    cache = VectorCache((factory or embedder_factory(settings))("minilm"), settings.image_storage_root.parent / "eval-cache")
    corpus = chunk_files(files, cfg, counter)
    docs = {d["id"]: d for d in load_documents(settings.benchmarks_dir)["documents"]}
    rows, formats = [], []
    with tempfile.TemporaryDirectory(prefix="kb-uploads-") as tmp:
        uploads = _upload_articles(settings, Path(tmp))
        for (doc_id, fmt), (article, cases, found) in uploads.items():
            others = [a for a, *_ in _first_format(uploads) if a.article_id != article.article_id]
            variants = [(fmt, article, cases)]
            if fmt in ("csv", "xlsx"):  # is the heading with the column names worth it?
                md = re.sub(r"^#+ Columns: .*\n", "", article.parsed.raw_markdown, flags=re.M)
                from dataclasses import replace

                plain = replace(article, parsed=parse_article(md))
                variants.append((f"{fmt}, without column headings", plain, cases_for(docs[doc_id], fmt, plain)))
            for name, art, questions in variants:
                index = OfflineIndex(corpus + chunk_files([*others, art], cfg, counter), cache)
                scored = _count_missing_evidence(R.score_cases({"name": f"{doc_id} ({name})"}, questions, index.rank), questions)
                rows += scored
                item = {"document": doc_id, "format": name, "summary": _short(R.summarize(scored)), "warnings": found["warnings"],
                        "answers_extracted": sum(bool(c["evidence"]) for c in questions), "answers": len(questions)}
                if fmt.startswith("scan"):
                    item["word_accuracy"] = _word_accuracy(_source_text(docs[doc_id]), found["markdown"])
                formats.append(item)
    cache.save()
    main = [r for r in rows if "without" not in r["system"]]
    result = {"created_at": _now(), "chunking": BASELINE_CONFIG, "model": "minilm", "articles_searched": len(files) + len(docs),
              "formats": formats, "all": _short(R.summarize(main)), "note": LABEL_NOTE}
    lines = [f"# Retrieval from uploaded documents ({result['created_at'][:10]})", "",
             f"{len(docs)} invented documents were generated in every format, run through the upload extractor and searched together "
             f"with {len(files)} real articles (`minilm`, `{BASELINE_CONFIG}`, exact search in memory). {LABEL_NOTE} The scans were "
             "also used while building the OCR step, so their scores are optimistic.", "", *_head("Answers extracted", "OCR word accuracy"),
             *(_row(f"{f['document']} ({f['format']})", f["summary"], f"{f['answers_extracted']}/{f['answers']}",
                    _n(f.get("word_accuracy"))) for f in formats), _row("**All formats**", result["all"], "", "")]
    _write(settings, "retrieval_uploads", result, lines, rows)
    return result


# ----------------------------------------------------------------------------------------- chunking
def compare_chunking(settings: Settings, config_ids=CHUNKINGS, *, factory=None, counter=None, files=None,
                     progress: Callable[[str], None] = log.info) -> dict:
    from kb.content.tokens import reference_counter

    counter = counter or reference_counter()
    inv = scan(settings.content_root)
    files = inv.files if files is None else files
    cases, labels = _dev_cases(settings, Inventory(inv.root, files, [], [], []))
    cache = VectorCache((factory or embedder_factory(settings))("minilm"), settings.image_storage_root.parent / "eval-cache")
    rows, entries, scored = [], [], {}
    with tempfile.TemporaryDirectory(prefix="kb-chunks-") as tmp:
        uploads = _first_format(_upload_articles(settings, Path(tmp)))
        everything = [*files, *(a for a, *_ in uploads)]
        upload_cases = [c for _, cs, _ in uploads for c in cs]
        for cid in dict.fromkeys([config_ids[0], *config_ids]):
            cfg: ChunkingConfig = parse_config_id(cid)
            t0 = time.perf_counter()
            chunks = chunk_files(everything, cfg, counter, embed=cache.documents)
            chunk_s, before = time.perf_counter() - t0, (cache.embedded, cache.seconds)
            index = OfflineIndex(chunks, cache)
            help_rows = R.score_cases({"name": cid}, cases, index.rank)
            upload_rows = _count_missing_evidence(R.score_cases({"name": f"{cid} (uploads)"}, upload_cases, index.rank), upload_cases)
            add_budget_metric(help_rows, cases, index)
            add_budget_metric(upload_rows, upload_cases, index)
            rows += help_rows + upload_rows
            scored[cid] = (help_rows, upload_rows)
            tokens = [c.token_count for _, c in chunks]
            entries.append({
                "config": cid, "chunks": len(chunks), "mean_tokens": round(M.mean(tokens), 1), "max_input_tokens":
                max(c.embed_token_count for _, c in chunks), "indexed_tokens": sum(c.embed_token_count for _, c in chunks),
                "chunk_seconds": round(chunk_s, 1), "newly_embedded": cache.embedded - before[0],
                "embed_seconds": round(cache.seconds - before[1], 1),
                **{part: {**_short(R.summarize(r)), BUDGET: M.mean([x["metrics"][BUDGET] for x in r if x["answerable"]])}
                   for part, r in (("help", help_rows), ("uploads", upload_rows))}})
            cache.save()
            progress(f"{cid}: {len(chunks)} chunks, nDCG@10 {entries[-1]['help']['ndcg@10']:.3f}, evidence@5 "
                     f"{entries[-1]['help']['evidence_hit@5']:.3f}")
    base = entries[0]["config"]
    for e in entries[1:]:
        e["vs_baseline"] = {"help": compare(scored[base][0], scored[e["config"]][0]),
                            "uploads": compare(scored[base][1], scored[e["config"]][1])}
    result = {"created_at": _now(), "model": "minilm", "baseline": base, "split": "dev", "labels": labels,
              "articles": len(everything), "strategies": entries}
    diff = lambda e, part, k: _difference((e.get("vs_baseline") or {}).get(part, {}).get(k))  # noqa: E731
    lines = [f"# Chunking strategies ({result['created_at'][:10]})", "",
             f"MiniLM, exact search in memory over {len(files)} articles and {len(uploads)} synthetic uploads. Baseline `{base}`. "
             "Evidence@k: a passage that touches the answer is among the first k, which favours large chunks. Full@1000: one passage "
             "holds the complete answer within the first 1,000 tokens read, a fair comparison across chunk sizes. Differences are paired bootstrap means with 95 % "
             f"intervals; * = the interval excludes zero. With {len(entries) - 1} comparisons an occasional * is expected by chance.", "",
             *_label_lines(labels), "", "## Help article questions", "",
             *_head("Full@1000", "Chunks", "Mean tokens", "Δ nDCG@10", "Δ Evidence@5", "Δ Full@1000"),
             *(_row(f"`{e['config']}`", e["help"], _n(e["help"][BUDGET]), e["chunks"], e["mean_tokens"], diff(e, "help", "ndcg@10"),
                    diff(e, "help", "evidence_hit@5"), diff(e, "help", BUDGET)) for e in entries), "", "## Questions about uploaded documents", "",
             *_head("Full@1000", "Δ Evidence@5", "Δ Full@1000"),
             *(_row(f"`{e['config']}`", e["uploads"], _n(e["uploads"][BUDGET]), diff(e, "uploads", "evidence_hit@5"), diff(e, "uploads", BUDGET))
               for e in entries)]
    _write(settings, "chunking_comparison", result, lines, rows)
    return result


# --------------------------------------------------------------------------------------- embeddings
def compare_embeddings(settings: Settings, keys: list[str], *, config_id: str = BASELINE_CONFIG, make=None, counter=None,
                       files=None, simulated: bool = False) -> dict:
    """``make(key)`` returns an embedder. ``simulated`` marks stand-in models: nothing is saved under their name."""
    from kb.content.tokens import reference_counter

    counter = counter or reference_counter()
    make = make or embedder_factory(settings)
    inv = scan(settings.content_root)
    files = inv.files if files is None else files
    cases, labels = _dev_cases(settings, Inventory(inv.root, files, [], [], []))
    chunks = chunk_files(files, parse_config_id(config_id), counter)
    entries, scored, rows = [], {}, []
    for key in dict.fromkeys(["minilm", *keys]):
        embedder = make(key)
        if embedder.spec.key != key:
            raise RuntimeError(f"embedder {embedder.spec.key} does not match {key}")
        cache = VectorCache(embedder, None if simulated else settings.image_storage_root.parent / "eval-cache")
        try:
            index = OfflineIndex(chunks, cache)
        finally:
            cache.save()  # finished vectors are kept even when a later batch fails
        t0 = time.perf_counter()
        scored[key] = R.score_cases({"name": key}, cases, index.rank)
        query_s = time.perf_counter() - t0
        rows += scored[key]
        entries.append({"key": key, "model_id": MODEL_SPECS[key].model_id, "dimension": MODEL_SPECS[key].dimension,
                        "help": _short(R.summarize(scored[key])), "newly_embedded": cache.embedded,
                        "embed_seconds": round(cache.seconds, 1), "query_ms_mean": round(query_s * 1000 / len(cases), 1),
                        "vector_mb": round(len(chunks) * MODEL_SPECS[key].dimension * 4 / 2 ** 20, 1)})
        del embedder
    for e in entries[1:]:
        e["vs_minilm"] = compare(scored["minilm"], scored[e["key"]])
    result = {"created_at": _now(), "simulated": simulated, "chunking": config_id, "split": "dev", "labels": labels,
              "articles": len(files), "chunks": len(chunks), "models": entries}
    if simulated:
        return result
    lines = [f"# Embedding models ({result['created_at'][:10]})", "",
             f"The same {len(chunks)} chunks (`{config_id}`), exact search in memory. Differences against MiniLM are paired bootstrap "
             "means with 95 % intervals; * = the interval excludes zero.", "", *_label_lines(labels), "",
             *_head("Dimensions", "Vectors MB", "Δ nDCG@10", "Δ Evidence@5"),
             *(_row(e["key"], e["help"], e["dimension"], e["vector_mb"], *(_difference((e.get("vs_minilm") or {}).get(k))
                                                                        for k in ("ndcg@10", "evidence_hit@5"))) for e in entries)]
    _write(settings, "embedding_comparison", result, lines, rows)
    return result


__all__ = ["CHUNKINGS", "COMPARE_KEYS", "compare_chunking", "compare_embeddings", "evaluate_current", "evaluate_uploads"]
