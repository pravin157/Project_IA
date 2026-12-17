"""Shared fixtures.

Markers:
  db     needs the isolated test database (intoaec_kb_test); skipped with a reason when unavailable
  model  needs real cached Hugging Face weights; skipped with a reason when unavailable
  realdb read-only checks against the real intoaec_kb index (never writes)
Pure tests use neither and always run.
"""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from kb.config import load_settings  # noqa: E402
from kb.embeddings.specs import MODEL_SPECS  # noqa: E402

TEST_DB_NAME = "intoaec_kb_test"
KB_TABLES = ["chunk_image_refs", "chunk_embeddings", "article_image_refs", "image_assets", "article_chunks",
             "benchmark_runs", "embedding_profiles", "chunking_configs", "article_revisions", "articles",
             "ingestion_runs"]


@pytest.fixture(scope="session")
def settings():
    return load_settings()


def png_bytes(w=8, h=6, color=(200, 30, 30)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class FakeEmbedder:
    """Deterministic hashing embedder with the SAME spec as a real model, used only to test the
    pipeline mechanics (idempotence/versioning). It is never counted as end-to-end proof."""

    def __init__(self, key="minilm", fail_after: int | None = None):
        self.spec = MODEL_SPECS[key]
        self.calls = 0
        self.embedded_texts: list[str] = []
        self.fail_after = fail_after
        self.load_seconds = 0.0

    @property
    def dimension(self):
        return self.spec.dimension

    def _vec(self, text):
        seed = int(hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:8], 16)
        v = np.random.default_rng(seed).standard_normal(self.dimension).astype(np.float32)
        return v / np.linalg.norm(v)

    def embed_documents(self, texts):
        self.calls += 1
        if self.fail_after is not None and len(self.embedded_texts) + len(texts) > self.fail_after:
            raise RuntimeError("simulated embedding failure")
        self.embedded_texts.extend(texts)
        return np.stack([self._vec(self.spec.document_prefix + t) for t in texts])

    def embed_query(self, text):
        return self._vec(self.spec.document_prefix + text)  # identical text -> identical vector

    def count_input_tokens(self, texts, query=False):
        return [len(t.split()) + 2 for t in texts]

    def metadata(self):
        return {"model_id": self.spec.model_id, "fake": True}


@pytest.fixture
def fake_embedder():
    return FakeEmbedder()


@pytest.fixture(scope="session")
def test_db_url(settings):
    url = settings.test_database_url
    if not url:
        pytest.skip("DATABASE_URL not configured (.env.kb); DB tests skipped")
    return url


@pytest.fixture
def db(test_db_url):
    """Autocommit connection to the ISOLATED test database, migrated and emptied before each test."""
    from kb.db.connection import DatabaseUnavailable, connect
    from kb.db.migrate import migrate

    try:
        conn = connect(test_db_url, autocommit=True)
    except DatabaseUnavailable as exc:
        pytest.skip(f"test database unavailable: {exc}")
    assert conn.info.dbname == TEST_DB_NAME, "refusing to run destructive test setup outside intoaec_kb_test"
    migrate(conn)
    conn.execute("TRUNCATE " + ", ".join(KB_TABLES) + " RESTART IDENTITY CASCADE")
    yield conn
    conn.close()


@pytest.fixture
def real_db(settings):
    from kb.db.connection import DatabaseUnavailable, connect

    try:
        conn = connect(settings.database_url, autocommit=True)
    except DatabaseUnavailable as exc:
        pytest.skip(f"real database unavailable: {exc}")
    conn.execute("SET default_transaction_read_only = on")
    yield conn
    conn.close()


def model_cached(key: str) -> bool:
    spec = MODEL_SPECS[key]
    root = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    return (root / ("models--" + spec.model_id.replace("/", "--")) / "snapshots" / spec.revision).is_dir()


ARTICLE_A = """---
article_id: '1001'
category: Lead
parent_category: IntoAEC Help
source_url: https://example.invalid/articles/1001
title: Convert a Lead
---

# Convert a Lead

# **Convert a Lead**

Intro paragraph about converting leads into clients in the Lead Manager.

## Open the Lead Manager

* Go to **Lead Manager** from the sidebar.![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/1/original/a.png?1)Pick a lead.

## Mark as Won

1. Click **Won** on the lead card.
2. Confirm the conversion in the pop-up.![](https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/data/helpdesk/attachments/production/2/original/b.png?2)

| Status | Meaning |
| --- | --- |
| Won | Converted to a client |
"""

ARTICLE_B = """---
article_id: '1002'
category: Schedule
parent_category: IntoAEC Help
title: Gantt View — Überblick
---

# Gantt View — Überblick

## Add a sub-schedule

Open the Gantt view and add phases, sub-schedules and child phases to plan the work. Drag bars to adjust dates.

![](https://evil.example.com/x.png)
"""


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "help-articles"
    (root / "IntoAEC Help" / "Lead").mkdir(parents=True)
    (root / "IntoAEC Help" / "Schedule — Plan").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    (root / ".obsidian" / "app.json").write_text("{}", encoding="utf-8")
    (root / "IntoAEC Help" / "Lead" / "Convert a Lead-1001.md").write_text(ARTICLE_A, encoding="utf-8")
    (root / "IntoAEC Help" / "Schedule — Plan" / "Gantt-1002.md").write_text(ARTICLE_B, encoding="utf-8")
    (root / "IntoAEC Help" / "Lead" / "notes.txt").write_text("not markdown", encoding="utf-8")
    return root
