"""Real embedding models (cached pinned weights) and read-only checks on the real intoaec_kb index."""
from __future__ import annotations

import numpy as np
import pytest

from kb.embeddings.base import EmbeddingError
from kb.embeddings.specs import MODEL_SPECS, REFERENCE_TOKENIZER

from .conftest import model_cached

_EMB: dict = {}


def emb(key):
    if not model_cached(key):
        pytest.skip(f"{MODEL_SPECS[key].model_id}@{MODEL_SPECS[key].revision[:8]} not cached locally")
    if key not in _EMB:
        from kb.embeddings.st_embedder import SentenceTransformerEmbedder

        _EMB.clear()
        _EMB[key] = SentenceTransformerEmbedder(key, "cpu", 8)
    return _EMB[key]


@pytest.mark.model
@pytest.mark.parametrize("key", list(MODEL_SPECS))
def test_real_model_dimensions_vectors_and_batch_consistency(key):
    e = emb(key)
    docs = ["Convert a Lead\nSection: Mark as Won\n\nClick Won on the lead card.",
            "Gantt View\n\nAdd sub-schedules and child phases."]
    v = e.embed_documents(docs)
    assert v.shape == (2, MODEL_SPECS[key].dimension) and v.dtype == np.float32
    assert np.all(np.isfinite(v)) and np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-4)
    single = e.embed_documents(docs[:1])[0]
    assert float(single @ v[0]) > 0.9999  # batch vs single consistency
    q = e.embed_query("how do I convert a lead into a client")
    assert q.shape == (MODEL_SPECS[key].dimension,)
    assert float(q @ v[0]) > float(q @ v[1])  # sanity: relevant doc closer
    meta = e.metadata()
    assert meta["model_revision"] == MODEL_SPECS[key].revision and meta["dimension"] == MODEL_SPECS[key].dimension


@pytest.mark.model
@pytest.mark.parametrize("key", list(MODEL_SPECS))
def test_prefixes_are_applied_and_counted_with_special_tokens(key):
    e = emb(key)
    spec = MODEL_SPECS[key]
    base = e.tokenizer("hello world", add_special_tokens=True)["input_ids"]
    n_doc = e.count_input_tokens(["hello world"])[0]
    n_q = e.count_input_tokens(["hello world"], query=True)[0]
    pre_doc = len(e.tokenizer(spec.document_prefix, add_special_tokens=False)["input_ids"]) if spec.document_prefix else 0
    pre_q = len(e.tokenizer(spec.query_prefix, add_special_tokens=False)["input_ids"]) if spec.query_prefix else 0
    assert n_doc == len(base) + pre_doc and n_q == len(base) + pre_q
    if key == "e5-base":
        assert e.doc_inputs(["x"]) == ["passage: x"]
        a, b = e.embed_query("lead"), e.embed_documents(["lead"])[0]
        assert float(a @ b) < 0.9999  # different prefixes -> different vectors


@pytest.mark.model
@pytest.mark.parametrize("key", list(MODEL_SPECS))
def test_overlong_and_empty_inputs_are_rejected_not_truncated(key):
    e = emb(key)
    with pytest.raises(EmbeddingError, match="refusing to truncate"):
        e.embed_documents(["word " * (MODEL_SPECS[key].max_seq_length + 10)])
    with pytest.raises(EmbeddingError):
        e.embed_documents(["  "])
    with pytest.raises(EmbeddingError):
        e.embed_query("")


@pytest.mark.model
def test_all_candidates_share_the_reference_wordpiece_vocabulary():
    from kb.content.tokens import reference_counter

    ref = reference_counter().tokenizer
    for key in MODEL_SPECS:
        tok = emb(key).tokenizer
        assert tok.get_vocab() == ref.get_vocab(), key
    assert REFERENCE_TOKENIZER[0] == MODEL_SPECS["minilm"].model_id


# ------------------------------------------------------------------ real index, read-only

@pytest.mark.realdb
def test_real_index_has_valid_vectors_and_complete_active_profile(real_db):
    rows = real_db.execute(
        """SELECT p.profile_id, p.dimension, count(e.chunk_id), min(vector_dims(e.embedding)), max(vector_dims(e.embedding)),
                  min(vector_norm(e.embedding)), max(vector_norm(e.embedding))
           FROM embedding_profiles p JOIN chunk_embeddings e USING (profile_id) GROUP BY 1,2""").fetchall()
    if not rows:
        pytest.skip("real index has no embeddings yet")
    for pid, dim, n, mn, mx, nmin, nmax in rows:
        assert n > 0 and mn == mx == dim
        assert 0.999 < nmin <= nmax < 1.001
    missing = real_db.execute(
        """SELECT p.profile_id, count(*) FROM embedding_profiles p JOIN published_chunks c
               ON c.chunking_config_id = p.chunking_config_id
           LEFT JOIN chunk_embeddings e ON e.chunk_id = c.chunk_id AND e.profile_id = p.profile_id
           WHERE p.is_active AND e.chunk_id IS NULL GROUP BY 1""").fetchall()
    assert missing == []


@pytest.mark.realdb
@pytest.mark.model
def test_real_semantic_search_returns_known_article_with_existing_images(real_db, settings):
    from kb.db.repo import active_profile
    from kb.embeddings.base import profile_id_for
    from kb.retrieval.search import Searcher
    from kb.storage.provider import LocalStorageProvider

    pid = active_profile(real_db) or profile_id_for("bge-small", "hc-v1-t192-o32")
    if not real_db.execute("SELECT 1 FROM chunk_embeddings WHERE profile_id=%s LIMIT 1", (pid,)).fetchone():
        pytest.skip(f"no vectors for {pid}")
    from kb.embeddings.base import parse_profile_id

    key = parse_profile_id(pid).model_key
    prov = LocalStorageProvider(settings.image_storage_root, settings.image_base_url, url_enabled=True)
    s = Searcher(real_db, embedder_factory=lambda k: emb(key), provider=prov)
    r = s.search("How do I convert a lead into a client?", profile_id=pid, top_k=5)
    ids = [h.article_id for h in r.hits]
    assert {"1060000097102", "1060000100933"} & set(ids), ids
    hit = next(h for h in r.hits if h.article_id in ("1060000097102", "1060000100933"))
    assert hit.source_url.startswith("https://intoaecorg.freshdesk.com/") and hit.evidence
    imgs = [i for h in r.hits for i in h.images if i.status == "stored"]
    assert imgs and all(i.file_exists and prov.exists(i.storage_key) for i in imgs)
