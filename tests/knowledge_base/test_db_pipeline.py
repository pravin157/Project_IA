"""Integration tests against the REAL local PostgreSQL + pgvector, in the isolated intoaec_kb_test DB.

The pipeline-mechanics tests use FakeEmbedder (deterministic vectors with a real model's spec) and a
fake image fetcher; they prove idempotence/versioning/rollback logic, not model quality.
"""
from __future__ import annotations

import dataclasses

import numpy as np
import psycopg
import pytest

from kb.content.chunker import ChunkingConfig
from kb.content.tokens import WordPieceApproxCounter
from kb.db.migrate import migrate
from kb.db.repo import activate_profile, ensure_chunking_config, ensure_profile
from kb.embeddings.base import profile_id_for
from kb.ingestion import pipeline as PL
from kb.retrieval.search import SearchError, Searcher, lexical_chunks, vector_chunks
from kb.storage import images as I
from kb.storage.provider import LocalStorageProvider

from .conftest import FakeEmbedder, png_bytes

pytestmark = pytest.mark.db
CFG = ChunkingConfig(target_tokens=40, overlap_tokens=8, min_tokens=10)
PID = profile_id_for("minilm", CFG.config_id)
COUNTER = WordPieceApproxCounter()


@pytest.fixture
def kb_settings(settings, corpus, tmp_path):
    return dataclasses.replace(settings, content_root=corpus, image_storage_root=tmp_path / "images",
                               database_url=settings.test_database_url)


@pytest.fixture
def fake_fetch(monkeypatch):
    calls = []

    def fetch(url, allowlist, session=None):
        if not I.is_allowed_url(url, allowlist):
            raise I.ImageRejected("host/path not in the fetch allowlist")
        calls.append(url)
        return png_bytes(color=(len(url) % 255, 10, 10))

    monkeypatch.setattr(PL.img, "fetch_url", fetch)
    return calls


def run(db, s, emb=None, **kw):
    emb = emb or FakeEmbedder()
    return PL.ingest(db, s, profiles=[PID], embedder_factory=lambda k: emb, chunk_configs=[CFG],
                     counter=COUNTER, **kw), emb


# ------------------------------------------------------------------ schema & pgvector

def test_extension_and_migrations_are_repeatable(db):
    assert db.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()[0] >= "0.8"
    assert migrate(db) == []
    with pytest.raises(ValueError):
        migrate(_non_autocommit(db))


def _non_autocommit(db):
    class X:
        autocommit = False
    return X()


def test_nearest_neighbour_sanity_and_profile_isolation(db):
    with db.transaction():
        ensure_chunking_config(db, CFG)
        ensure_profile(db, PID)
        ensure_profile(db, profile_id_for("e5-base", CFG.config_id))
    db.execute("INSERT INTO articles (article_id, title, category, rel_path) VALUES ('a1','T','Lead','x.md')")
    rid = db.execute("INSERT INTO article_revisions (article_id, content_sha256, rel_path, title, raw_markdown, "
                     "normalized_markdown, plain_text) VALUES ('a1', repeat('a',64), 'x.md', 'T', 'r', 'n', 'p') "
                     "RETURNING revision_id").fetchone()[0]
    ids = []
    for i in range(3):
        cid = f"{i:032x}"
        ids.append(cid)
        db.execute("INSERT INTO article_chunks (chunk_id, revision_id, article_id, chunking_config_id, ordinal, "
                   "char_start, char_end, chunk_text, embed_text, embed_text_sha256, token_count, embed_token_count) "
                   "VALUES (%s,%s,'a1',%s,%s,0,1,%s,%s,repeat('b',64),1,1)", (cid, rid, CFG.config_id, i, f"t{i} ünï", f"t{i}"))
    db.execute("UPDATE articles SET current_revision_id = %s", (rid,))
    vecs = np.eye(384, dtype=np.float32)[:3]
    vecs[2] = (vecs[0] * 0.9 + vecs[1] * 0.1) / np.linalg.norm(vecs[0] * 0.9 + vecs[1] * 0.1)
    for cid, v in zip(ids, vecs):
        db.execute("INSERT INTO chunk_embeddings (profile_id, chunk_id, embedding, dims, input_sha256) VALUES (%s,%s,%s,384,repeat('c',64))",
                   (PID, cid, v))
    rows = vector_chunks(db, PID, vecs[0], 3)
    assert [r[0] for r in rows] == [ids[0], ids[2], ids[1]]
    assert rows[0][-1] == pytest.approx(0.0, abs=1e-6)
    # wrong dimension for the profile is rejected (trigger) and a 768-d profile never sees 384-d vectors
    with pytest.raises(psycopg.errors.RaiseException, match="expects 768"):
        db.execute("INSERT INTO chunk_embeddings (profile_id, chunk_id, embedding, dims, input_sha256) VALUES (%s,%s,%s,384,repeat('c',64))",
                   (profile_id_for("e5-base", CFG.config_id), ids[0], vecs[0]))
    with pytest.raises(SearchError, match="expects"):
        vector_chunks(db, profile_id_for("e5-base", CFG.config_id), vecs[0], 3)
    # zero vectors and NaN are rejected by the database
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO chunk_embeddings (profile_id, chunk_id, embedding, dims, input_sha256) VALUES (%s,%s,%s,384,repeat('c',64))",
                   (PID, ids[1], np.zeros(384, dtype=np.float32)))
    with pytest.raises(psycopg.DataError):
        bad = np.ones(384, dtype=np.float32)
        bad[0] = np.nan
        db.execute("SELECT %s::vector", (bad,))
    # profiles are immutable
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        db.execute("UPDATE embedding_profiles SET dimension = 999 WHERE profile_id = %s", (PID,))
    # error inside a transaction rolls back cleanly
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction():
            db.execute("INSERT INTO articles (article_id, title, category, rel_path) VALUES ('a2','T','x','y')")
            db.execute("INSERT INTO articles (article_id, title, category, rel_path) VALUES ('a2','T','x','y')")
    assert db.execute("SELECT count(*) FROM articles WHERE article_id='a2'").fetchone()[0] == 0


def test_sql_injection_strings_are_data(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    evil = "'); DROP TABLE articles; --"
    lexical_chunks(db, CFG.config_id, evil, 5)  # must not raise; the string is only a bound parameter
    assert db.execute("SELECT count(*) FROM articles").fetchone()[0] == 2
    s = Searcher(db)
    r = s.search(evil, mode="lexical", chunking_config_id=CFG.config_id, categories=[evil])
    assert r.hits == []


# ------------------------------------------------------------------ ingestion lifecycle

def test_first_ingest_then_identical_rerun_is_a_noop(db, kb_settings, fake_fetch):
    r1, e1 = run(db, kb_settings)
    assert r1.status == "succeeded", r1.errors
    c = r1.counts
    assert c["new_revisions"] == 2 and c["new_chunks"] > 0 and c["published_changed"] == 2
    assert c["embeddings"][PID]["embedded"] == c["new_chunks"]
    # allowlisted images stored; the evil.example.com image is rejected without any fetch
    assert c["image_refs_new"] == {"stored": 2, "failed": 0, "rejected": 1, "retried_ok": 0}
    assert all("evil" not in u for u in fake_fetch)
    n_fetch = len(fake_fetch)
    snapshot = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in
                ("articles", "article_revisions", "article_chunks", "chunk_embeddings", "image_assets", "article_image_refs")}

    r2, e2 = run(db, kb_settings)
    assert r2.status == "succeeded"
    assert r2.counts["new_revisions"] == 0 and r2.counts["new_chunks"] == 0
    assert r2.counts["embeddings"][PID]["embedded"] == 0 and e2.calls == 0
    assert r2.counts["published_changed"] == 0 and r2.counts["published_unchanged"] == 2
    assert len(fake_fetch) == n_fetch  # images reused from verified files
    after = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in snapshot}
    assert after == snapshot


def test_edit_updates_only_affected_content_and_hides_old_revision(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    old_rev = db.execute("SELECT current_revision_id FROM articles WHERE article_id='1001'").fetchone()[0]
    p = next(kb_settings.content_root.rglob("Convert a Lead-1001.md"))
    p.write_text(p.read_text(encoding="utf-8").replace("Confirm the conversion in the pop-up.",
                                                       "Confirm the conversion in the dialog box."), encoding="utf-8")
    r, emb = run(db, kb_settings)
    assert r.status == "succeeded" and r.counts["new_revisions"] == 1 and r.counts["published_changed"] == 1
    st = r.counts["embeddings"][PID]
    assert st["reused"] > 0 and 0 < st["embedded"] < st["missing"]  # unchanged sections reuse vectors
    assert all("1002" not in t for t in emb.embedded_texts)
    new_rev = db.execute("SELECT current_revision_id FROM articles WHERE article_id='1001'").fetchone()[0]
    assert new_rev != old_rev
    texts = [r[0] for r in db.execute("SELECT chunk_text FROM published_chunks WHERE article_id='1001'").fetchall()]
    assert any("dialog box" in t for t in texts) and not any("pop-up" in t for t in texts)
    assert db.execute("SELECT count(*) FROM article_revisions WHERE article_id='1001'").fetchone()[0] == 2  # provenance kept
    hits = vector_chunks(db, PID, FakeEmbedder().embed_query("x"), 50)
    assert all(h[1] in ("1001", "1002") for h in hits)
    assert not any("pop-up" in h[6] for h in hits)  # stale revision never leaks into search


def test_failed_embedding_keeps_previous_published_revision(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    before = dict(db.execute("SELECT article_id, current_revision_id FROM articles").fetchall())
    p = next(kb_settings.content_root.rglob("Gantt-1002.md"))
    p.write_text(p.read_text(encoding="utf-8") + "\n## New section\n\nBrand new paragraph about baselines and critical path.\n",
                 encoding="utf-8")
    r, _ = run(db, kb_settings, emb=FakeEmbedder(fail_after=0))
    assert r.status == "partial" and any(e["stage"] == "embed" for e in r.errors)
    assert r.counts["publish_blocked"] == 1
    after = dict(db.execute("SELECT article_id, current_revision_id FROM articles").fetchall())
    assert after == before  # search still serves the last good revision
    assert not db.execute("SELECT count(*) FROM published_chunks WHERE chunk_text LIKE '%Brand new paragraph%'").fetchone()[0]
    # recovery run completes and publishes
    r2, _ = run(db, kb_settings)
    assert r2.status == "succeeded" and r2.counts["published_changed"] == 1
    status = db.execute("SELECT status FROM ingestion_runs ORDER BY run_id").fetchall()
    assert [s[0] for s in status] == ["succeeded", "partial", "succeeded"]


def test_removed_article_is_reported_then_soft_deactivated_only_on_request(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    next(kb_settings.content_root.rglob("Gantt-1002.md")).unlink()
    r, _ = run(db, kb_settings)
    assert r.counts["missing_from_source"] == ["1002"] and r.counts["deactivated"] == []
    assert db.execute("SELECT is_active FROM articles WHERE article_id='1002'").fetchone()[0] is True
    r, _ = run(db, kb_settings, deactivate_missing=True)
    assert r.counts["deactivated"] == ["1002"]
    assert db.execute("SELECT is_active FROM articles WHERE article_id='1002'").fetchone()[0] is False
    assert db.execute("SELECT count(*) FROM article_revisions WHERE article_id='1002'").fetchone()[0] == 1  # not deleted
    assert db.execute("SELECT count(*) FROM published_chunks WHERE article_id='1002'").fetchone()[0] == 0


def test_activation_requires_complete_vectors_and_explicit_replace(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    out = activate_profile(db, PID)
    assert out["active_profile"] == PID
    other = profile_id_for("bge-small", CFG.config_id)
    with db.transaction():
        ensure_profile(db, other)
    with pytest.raises(RuntimeError, match="already active"):
        activate_profile(db, other)
    with pytest.raises(RuntimeError, match="incomplete"):
        activate_profile(db, other, allow_replace=True)
    assert db.execute("SELECT profile_id FROM embedding_profiles WHERE is_active").fetchall() == [(PID,)]


def test_search_returns_evidence_citation_images_and_filters(db, kb_settings, fake_fetch):
    run(db, kb_settings)
    prov = LocalStorageProvider(kb_settings.image_storage_root, "http://127.0.0.1:8000/images", url_enabled=True)
    s = Searcher(db, embedder_factory=lambda k: FakeEmbedder(), provider=prov)
    lex = s.search("convert lead won", mode="lexical", chunking_config_id=CFG.config_id, top_k=3)
    assert lex.hits and lex.hits[0].article_id == "1001"
    h = lex.hits[0]
    assert h.source_url == "https://example.invalid/articles/1001" and h.heading_path and h.evidence
    chunks = s.search("lead manager sidebar won confirm conversion", mode="lexical", chunking_config_id=CFG.config_id,
                      top_k=10, level="chunk")
    stored = [i for hit in chunks.hits for i in hit.images]
    assert sorted(i.ordinal for i in stored) == [0, 1]  # both screenshots of 1001, in article order
    assert stored and all(i.file_exists and i.local_url and i.storage_key.startswith("images/") for i in stored)
    assert all(prov.verify(i.storage_key, i.storage_key.rsplit("/", 1)[1].split(".")[0]) for i in stored)
    # exact text match through the fake embedder: identical input text -> nearest neighbour
    emb_text = db.execute("SELECT embed_text FROM published_chunks WHERE article_id='1002' ORDER BY ordinal LIMIT 1").fetchone()[0]
    vec = s.search(emb_text, profile_id=PID, top_k=2, level="chunk")
    assert vec.hits[0].article_id == "1002" and vec.hits[0].score == pytest.approx(1.0, abs=1e-5)
    assert vec.hits[0].distance == pytest.approx(0.0, abs=1e-5)
    filt = s.search(emb_text, profile_id=PID, top_k=5, categories=["Lead"])
    assert filt.hits and all(x.category == "Lead" for x in filt.hits)
    assert s.search("zzqx unknownterm", mode="lexical", chunking_config_id=CFG.config_id).hits == []
    art = s.search(emb_text, profile_id=PID, top_k=5, level="article")
    assert len({x.article_id for x in art.hits}) == len(art.hits)  # one hit per article


def test_statement_timeout_and_db_unavailable(db, settings):
    from kb.db.connection import DatabaseUnavailable, connect

    Searcher(db, statement_timeout_ms=50)
    with pytest.raises(psycopg.errors.QueryCanceled):
        db.execute("SELECT pg_sleep(1)")
    with pytest.raises(DatabaseUnavailable) as e:
        connect("postgresql://nobody:wrongpass@127.0.0.1:5432/intoaec_kb_test")
    assert "wrongpass" not in str(e.value)
    with pytest.raises(DatabaseUnavailable):
        connect(None)
