"""Pure tests: hand-calculated metrics, search request validation, RRF, config/secrets, vectors."""
from __future__ import annotations

import math

import numpy as np
import pytest

from kb.config import dsn_with_database, redact_dsn, validate_profile_id, _load_env_file
from kb.embeddings.base import EmbeddingError, input_hash, parse_profile_id, profile_id_for, validate_vectors
from kb.evaluation import metrics as M
from kb.retrieval.search import SearchError, collapse_articles, rrf_fuse, validate_request

REL = {"A": 2, "B": 1, "C": 1}


def test_hit_recall_precision_mrr_hand_calculated():
    ranked = ["X", "B", "Y", "A", "Z"]
    assert M.hit_at_k(ranked, REL, 1) == 0 and M.hit_at_k(ranked, REL, 3) == 1
    assert M.recall_at_k(ranked, REL, 3) == pytest.approx(1 / 3)
    assert M.recall_at_k(ranked, REL, 5) == pytest.approx(2 / 3)
    assert M.precision_at_k(ranked, REL, 5) == pytest.approx(2 / 5)
    assert M.precision_at_k(["B"], REL, 5) == pytest.approx(1 / 5)  # incomplete list, denominator k
    assert M.mrr_at_k(ranked, REL) == pytest.approx(1 / 2)
    assert M.mrr_at_k(["X"] * 3 + ["A"], REL, k=3) == 0.0


def test_ndcg_hand_calculated_graded():
    ranked = ["B", "A"]
    dcg = (2**1 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3)
    idcg = (2**2 - 1) / math.log2(2) + 1 / math.log2(3) + 1 / math.log2(4)
    assert M.ndcg_at_k(ranked, REL) == pytest.approx(dcg / idcg)
    assert M.ndcg_at_k(["A", "B", "C"], REL) == pytest.approx(1.0)
    assert M.ndcg_at_k(["X"], {}) == 0.0


def test_zero_relevant_and_duplicates_do_not_inflate():
    assert M.recall_at_k(["A"], {}, 5) == 0.0
    m = M.article_metrics(["A", "A", "A", "X"], REL)
    assert m["recall@5"] == pytest.approx(1 / 3) and m["precision@5"] == pytest.approx(1 / 5)
    assert m["returned"] == 2 and m["unjudged@10"] == 1 and m["strict_hit@1"] == 1.0


def test_evidence_and_ann_recall():
    ev = [{"article_id": "A", "char_start": 100, "char_end": 120}]
    m = M.evidence_metrics([("A", 0, 50), ("A", 110, 300), ("B", 100, 120)], ev)
    assert m["evidence_hit@1"] == 0 and m["evidence_hit@3"] == 1 and m["evidence_mrr@10"] == pytest.approx(0.5)
    assert M.ann_recall_at_k(["a", "b", "x"], ["a", "b", "c"], 3) == pytest.approx(2 / 3)
    assert M.ann_recall_at_k([], [], 3) == 1.0
    with pytest.raises(ValueError):
        M.ann_recall_at_k([], [], 0)


def test_bootstrap_reproducible_and_paired_diff():
    vals = [0, 1, 1, 0, 1, 1, 1, 0]
    assert M.bootstrap_ci(vals) == M.bootstrap_ci(vals)
    lo, hi = M.bootstrap_ci(vals)
    assert lo <= M.mean(vals) <= hi
    d = M.paired_bootstrap_diff([1.0] * 20, [0.0] * 20)
    assert d["significant"] and d["mean_diff"] == 1.0
    assert not M.paired_bootstrap_diff([1, 0] * 10, [0, 1] * 10)["significant"]
    assert M.percentile([1, 2, 3, 4], 50) == 2.5


def test_rrf_and_article_collapse():
    fused = rrf_fuse([["a", "b", "c"], ["c", "a"]], k=60)
    assert [x for x, _ in fused] == ["a", "c", "b"]
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 62)
    rows = [("c1", "A"), ("c2", "A"), ("c3", "B")]
    assert [r[0] for r in collapse_articles(rows)] == ["c1", "c3"]


@pytest.mark.parametrize("q,k,cats", [("", 5, None), ("   ", 5, None), ("x" * 3000, 5, None), ("ok", 0, None),
                                      ("ok", 51, None), ("ok", True, None), ("ok", "5", None), ("ok", 5, "Lead"),
                                      ("ok", 5, [""]), ("ok", 5, ["x"] * 21)])
def test_search_request_validation(q, k, cats):
    with pytest.raises(SearchError):
        validate_request(q, k, cats)


def test_search_request_normalizes():
    assert validate_request("  how   to\nconvert ", 3, [" Lead "]) == ("how to convert", 3, ["Lead"])


def test_redaction_and_env_loader(tmp_path):
    assert redact_dsn("postgresql://u:s3cr3t@localhost:5432/db") == "postgresql://u:***@localhost:5432/db"
    assert "s3cr3t" not in redact_dsn("postgresql://u:s3cr3t@h/db?sslmode=require")
    assert redact_dsn(None) == "<unset>"
    f = tmp_path / ".env"
    f.write_text("# c\nA=1\nB='two'\nC=$(rm -rf /)\n", encoding="utf-8")
    assert _load_env_file(f) == {"A": "1", "B": "two", "C": "$(rm -rf /)"}  # never executed or expanded
    assert dsn_with_database("postgresql://u:p@h:1/x", "intoaec_kb_test").endswith("/intoaec_kb_test")
    with pytest.raises(ValueError):
        dsn_with_database("postgresql://u:p@h/x", "x; DROP DATABASE y")


@pytest.mark.parametrize("pid", ["x'; DROP TABLE articles; --", "A-upper", "", "a" * 70, "a b", "a/b"])
def test_profile_id_validation_blocks_injection(pid):
    with pytest.raises(ValueError):
        validate_profile_id(pid)


def test_profile_ids_bind_model_revision_and_chunk_config():
    pid = profile_id_for("e5-base", "hc-v1-t192-o32")
    assert pid == "e5-base.f52bf8ec.hc-v1-t192-o32"
    p = parse_profile_id(pid)
    assert p.spec.query_prefix == "query: " and p.spec.document_prefix == "passage: " and p.spec.dimension == 768
    with pytest.raises(EmbeddingError):
        parse_profile_id("e5-base.deadbeef.hc-v1-t192-o32")  # unpinned revision
    with pytest.raises(EmbeddingError):
        parse_profile_id("gpt.12345678.hc-v1-t192-o32")
    assert input_hash(pid, "x") != input_hash(profile_id_for("minilm", "hc-v1-t192-o32"), "x")


def test_vector_validation():
    assert validate_vectors(np.ones((2, 3)), 3).dtype == np.float32
    for bad, msg in ((np.ones((2, 4)), "expected"), (np.array([[np.nan, 1, 1]]), "NaN"),
                     (np.array([[np.inf, 1, 1]]), "NaN"), (np.zeros((1, 3)), "zero")):
        with pytest.raises(EmbeddingError, match=msg):
            validate_vectors(bad, 3)


def test_settings_repr_never_contains_credentials():
    import dataclasses

    from kb.config import load_settings

    s = dataclasses.replace(load_settings(), database_url="postgresql://u:topsecret@h/db",
                            admin_database_url="postgresql://a:adminsecret@h/postgres",
                            test_database_url="postgresql://u:topsecret@h/t")
    assert "topsecret" not in repr(s) and "adminsecret" not in repr(s) and "topsecret" not in str(s)
