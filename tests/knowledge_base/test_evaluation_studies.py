"""Chunking strategies, the embedding comparison and the offline evaluation."""
from __future__ import annotations

import dataclasses
import json

import numpy as np
import pytest

from kb.content.chunker import ChunkingConfig, chunk_article
from kb.content.inventory import Inventory, scan
from kb.content.parser import parse_article
from kb.content.strategies import group_units
from kb.content.tokens import WordPieceApproxCounter
from kb.embeddings.base import profile_id_for
from kb.evaluation import runner as R
from kb.evaluation import studies as T
from kb.evaluation.dataset import DatasetError
from kb.evaluation.experiments import embedder_factory, make_config, parse_config_id, vector_system
from kb.evaluation.offline import OfflineIndex, VectorCache, add_budget_metric, chunk_files, compare, refresh_cases, typo

from .conftest import FakeEmbedder

COUNTER = WordPieceApproxCounter()
TEXT = "---\narticle_id: '1'\ntitle: Pump guide\n---\n\n# Pump guide\n\nStart the pump with the green button. Wait for the lamp.\n\n" + "".join(
    f"## Part {i}\n\n" + " ".join(f"Sentence {i}.{j} explains valve {j} of section {i} in detail." for j in range(12))
    + "\n\n- Check the [manual page](https://example.invalid/a/b).\n\n| Valve | State |\n| --- | --- |\n| V1 | open |\n\n" for i in range(6))
ARTICLE = parse_article(TEXT)
OTHERS = ["fixed-v1", "para-v1", "section-v1", "sentence-v1", "semantic-v1"]


def fake_embed(texts):
    return np.stack([FakeEmbedder()._vec(t) for t in texts])


# --------------------------------------------------------------------------------------------- chunking
@pytest.mark.parametrize("version", ["hc-v1", *OTHERS])
def test_every_strategy_keeps_all_text_within_the_limits(version):
    cfg = parse_config_id(f"{version}-t96-o16")
    chunks = chunk_article("1", ARTICLE, cfg, COUNTER, fake_embed)
    md = ARTICLE.normalized_markdown
    covered = np.zeros(len(md), bool)
    for c in chunks:
        covered[c.char_start:c.char_end] = True
        assert c.token_count <= 96 + 2 and c.embed_token_count <= cfg.max_input_tokens
    for i in range(6):
        for j in range(12):
            at = md.index(f"Sentence {i}.{j} ")
            assert covered[at:at + 20].all(), (version, i, j)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert [c.chunk_id for c in chunks] == [c.chunk_id for c in chunk_article("1", ARTICLE, cfg, COUNTER, fake_embed)]


def test_strategies_cut_where_they_should():
    def starts(version, **kw):
        groups = group_units(ARTICLE.normalized_markdown, dataclasses.replace(make_config(96, 16), version=version, **kw), COUNTER, fake_embed)
        return groups, [ARTICLE.normalized_markdown[g[0].start:g[-1].end] for g in groups]

    _, texts = starts("section-v1")
    assert all(t.count("## Part") <= 1 for t in texts)  # never two sections together
    _, texts = starts("para-v1")
    assert any(t.count("## Part") and not t.startswith("#") for t in texts)  # ignores headings
    _, texts = starts("fixed-v1")
    assert any(not t.rstrip().endswith((".", "|")) for t in texts)  # cuts inside sentences
    assert not any("](" in t and "[manual page](https://example.invalid/a/b)" not in t for t in texts)  # but not inside links
    with pytest.raises(ValueError, match="needs an embedding model"):
        group_units(ARTICLE.normalized_markdown, parse_config_id("semantic-v1-t96-o0"), COUNTER)
    with pytest.raises(ValueError, match="unknown chunking strategy"):
        group_units(ARTICLE.normalized_markdown, parse_config_id("other-v9-t96-o0"), COUNTER)


def test_default_chunks_and_ids_did_not_change():
    """Stored vectors are keyed by these ids: the new strategies must not touch ``hc-v1``."""
    from kb.content.chunker import _pack, build_units

    cfg = ChunkingConfig()
    assert cfg.config_id == "hc-v1-t192-o32" and parse_config_id(cfg.config_id) == cfg
    assert parse_config_id("hc-v1-t192-o32-nh") == make_config(192, 32, enrich=False)
    md = ARTICLE.normalized_markdown
    groups = _pack(build_units(md, cfg, COUNTER), cfg)
    assert [(c.char_start, c.char_end) for c in chunk_article("1", ARTICLE, cfg, COUNTER)] == [(g[0].start, g[-1].end) for g in groups]
    for bad in ("hc-v1", "t192-o32", "hc-v1-t192-o32; DROP", "hc-v1-t192-o32-x"):
        with pytest.raises(ValueError, match="invalid chunking config id"):
            parse_config_id(bad)


# --------------------------------------------------------------------------------------- offline harness
def test_memory_search_ranks_like_exact_pgvector(db, settings, corpus):
    from kb.ingestion.pipeline import ingest

    cfg = make_config(64, 8)
    pid, emb = profile_id_for("minilm", cfg.config_id), FakeEmbedder()
    s = dataclasses.replace(settings, content_root=corpus)
    assert ingest(db, s, profiles=[pid], embedder_factory=lambda k: emb, chunk_configs=[cfg], counter=COUNTER,
                  fetch_images=False).status == "succeeded"
    index = OfflineIndex(chunk_files(scan(corpus).files, cfg, COUNTER), VectorCache(emb, None))
    for q in ("convert a lead", "gantt phases", "won"):
        stored, _ = R._rank(db, vector_system(pid), q, emb)
        memory, _ = index.rank(q)
        assert [r[0][0] for r in memory] == [r[0][0] for r in stored]
        assert [r[1] for r in memory] == pytest.approx([r[1] for r in stored], abs=1e-5)


def case(**kw):
    return {"query_id": "q1", "query": "convert", "query_type": "exact", "answerable": True, "split": "dev", "module": "Lead",
            "relevant": {"1001": 2, "gone": 1}, "evidence": [
                {"article_id": "1001", "text": "Click Won on the lead card", "char_start": 0, "char_end": 1},
                {"article_id": "1001", "text": "this sentence was edited away", "char_start": 5, "char_end": 9}], **kw}


def test_labels_are_matched_with_the_current_articles(corpus):
    inv = scan(corpus)
    cases, report = refresh_cases([case(), case(query_id="q2", relevant={"gone": 2}, evidence=[]),
                                   case(query_id="q3", relevant={}, evidence=[], answerable=False)], inv)
    assert [c["query_id"] for c in cases] == ["q1", "q3"] and cases[0]["relevant"] == {"1001": 2}
    [ev] = cases[0]["evidence"]
    md = next(f for f in inv.files if f.article_id == "1001").parsed.normalized_markdown
    assert md[ev["char_start"]:ev["char_end"]] == "Click **Won** on the lead card"
    assert report["dropped_queries"] == ["q2"] and report["removed_articles"] == ["gone"]
    assert report["evidence_spans_found"] == 1 and report["evidence_lost"][0]["text"].startswith("this sentence")


def test_lost_answers_count_as_misses_and_differences_are_paired():
    rows = [{"query_id": q, "answerable": True, "metrics": {"hit@1": v}} for q, v in (("a", 1.0), ("b", 0.0))]
    T._count_missing_evidence(rows, [{"query_id": "a", "evidence": []}, {"query_id": "b", "evidence": [1]}])
    assert rows[0]["metrics"]["evidence_hit@5"] == 0.0 and "evidence_hit@5" not in rows[1]["metrics"]
    better = [{**r, "metrics": {"hit@1": 1.0}} for r in rows]
    assert compare(rows, better, ("hit@1", "ndcg@10")) == {"hit@1": {"n": 2, "mean_diff": 0.5, "ci95": [0.0, 1.0], "significant": False}}


def test_budget_metric_needs_the_whole_answer_within_the_budget(corpus):
    files = scan(corpus).files
    index = OfflineIndex(chunk_files(files, make_config(64, 8), COUNTER), VectorCache(FakeEmbedder(), None))
    [c], _ = refresh_cases([case(evidence=case()["evidence"][:1])], Inventory(corpus, files, [], [], []))
    whole = next(x for f, x in index.chunks if x.char_start <= c["evidence"][0]["char_start"] and f.article_id == "1001"
                 and c["evidence"][0]["char_end"] <= x.char_end)
    query = {**c, "query": whole.embed_text}  # the stand-in model ranks identical text first
    for evidence, budget, want in ((c["evidence"], 1000, 1.0), (c["evidence"], whole.token_count - 1, 0.0),
                                   ([{**c["evidence"][0], "char_end": 10 ** 6}], 1000, 0.0)):
        rows = [{"query_id": "q1", "answerable": True, "metrics": {}}]
        add_budget_metric(rows, [{**query, "evidence": evidence}], index, budget)
        assert rows[0]["metrics"] == {f"evidence_full@{budget}t": want}


def test_typos_are_repeatable():
    assert typo("purchase order approval") == typo("purchase order approval") != "purchase order approval"
    assert sorted(typo("purchase order approval")) == sorted("purchase order approval") and typo("BOQ a b") == "BOQ a b"


@pytest.fixture
def study(settings, corpus, tmp_path):
    """Settings with the two test articles and a tiny frozen dataset about them."""
    from kb.evaluation.dataset import build, write

    inv = scan(corpus)
    bench = tmp_path / "bench"
    cases, man = build([{"q": "convert a lead", "type": "exact", "rel": {"1001": 2}, "ev": ["Click Won on the lead card"]},
                        {"q": "plan sub-schedules", "type": "exact", "rel": {"1002": 2}, "ev": ["sub-schedules and child phases"]}], inv)
    import hashlib

    for c in cases:
        c["split"] = "dev"
    man["dataset_sha256"] = hashlib.sha256("\n".join(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cases).encode()).hexdigest()
    write(cases, man, bench / "eval_v1")
    return dataclasses.replace(settings, content_root=corpus, benchmarks_dir=bench, results_dir=tmp_path / "results",
                               image_storage_root=tmp_path / "images", active_profile=None)


def test_current_index_evaluation_is_read_only_and_detects_regressions(db, study):
    import psycopg

    from kb.db.repo import activate_profile
    from kb.ingestion.pipeline import ingest

    cfg = ChunkingConfig()
    pid, emb = profile_id_for("minilm", cfg.config_id), FakeEmbedder()
    ingest(db, study, profiles=[pid], embedder_factory=lambda k: emb, chunk_configs=[cfg], counter=COUNTER, fetch_images=False)
    activate_profile(db, pid)
    with pytest.raises(SystemExit, match="no saved baseline"):
        T.evaluate_current(db, study, factory=lambda k: emb, check=True)
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        db.execute("DELETE FROM articles")
    res = T.evaluate_current(db, study, factory=lambda k: emb, save_baseline=True)
    assert [s["name"] for s in res["systems"]][0] == "search as deployed" and res["systems"][0]["summary"]["n"] == 2
    assert res["index_matches_content"] == {"missing_from_index": [], "only_in_index": []}
    assert T.evaluate_current(db, study, factory=lambda k: emb, check=True)["regressions"] == []
    saved = study.benchmarks_dir / "retrieval_baseline.json"
    data = json.loads(saved.read_text())
    data["metrics"]["ndcg@10"] += 0.5
    saved.write_text(json.dumps(data))
    assert [r["metric"] for r in T.evaluate_current(db, study, factory=lambda k: emb, check=True)["regressions"]] == ["ndcg@10"]
    report = (study.results_dir / "retrieval_current.md").read_text(encoding="utf-8")
    assert "not human-reviewed" in report and "keyword search (baseline)" in report


def test_chunking_comparison_reports_differences(study, monkeypatch):
    monkeypatch.setattr(T, "_upload_articles", lambda s, folder: {})
    res = T.compare_chunking(study, ("hc-v1-t64-o8", "fixed-v1-t64-o8", "semantic-v1-t64-o0"), factory=lambda k: FakeEmbedder(), counter=COUNTER)
    assert [e["config"] for e in res["strategies"]] == ["hc-v1-t64-o8", "fixed-v1-t64-o8", "semantic-v1-t64-o0"]
    assert "vs_baseline" not in res["strategies"][0] and res["strategies"][1]["vs_baseline"]["help"]["ndcg@10"]["n"] == 2
    assert (study.results_dir / "chunking_comparison.md").is_file()


def test_embedding_comparison_with_stand_in_models(study):
    res = T.compare_embeddings(study, ["bge-small"], make=FakeEmbedder, counter=COUNTER, simulated=True)
    assert [m["key"] for m in res["models"]] == ["minilm", "bge-small"]
    assert "vs_minilm" not in res["models"][0] and res["models"][1]["vs_minilm"]["ndcg@10"]["n"] == 2
    assert res["simulated"] and not study.results_dir.exists() and not (study.image_storage_root.parent / "eval-cache").exists()


def test_edited_dataset_is_refused(study):
    path = study.benchmarks_dir / "eval_v1" / "dataset.jsonl"
    path.write_text(path.read_text(encoding="utf-8").replace("convert a lead", "convert the lead"), encoding="utf-8")
    with pytest.raises(DatasetError, match="checksum"):
        T._dev_cases(study, Inventory(study.content_root, [], [], [], []))
