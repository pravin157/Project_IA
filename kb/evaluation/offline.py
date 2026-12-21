"""Exact retrieval in memory, for comparing chunking strategies and embedding models.

Nothing is written to PostgreSQL: articles are read from the content folder, chunked and embedded here and
ranked with the same cosine distance, tie-break and article collapse as exact pgvector search. Vectors are
cached in ``storage/eval-cache`` by the exact model input.
"""
from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from kb.content.chunker import Chunk, ChunkingConfig, chunk_article
from kb.content.inventory import Inventory, SourceFile
from kb.evaluation import metrics as M
from kb.evaluation import runner as R
from kb.evaluation.dataset import find_evidence

log = logging.getLogger(__name__)
COMPARE_KEYS = ("ndcg@10", "recall@5", "hit@1", "mrr@10", "evidence_hit@1", "evidence_hit@5", "evidence_full@1000t")


class VectorCache:
    """Document vectors by sha256 of the model input. ``embedded``/``seconds`` count only new work."""

    def __init__(self, embedder, folder: Path | None):
        self.embedder = embedder
        self.path = folder / f"{embedder.spec.key}.{embedder.spec.revision[:8]}.npz" if folder else None
        self.vectors: dict[str, np.ndarray] = {}
        self.embedded, self.seconds = 0, 0.0
        if self.path and self.path.is_file():
            with np.load(self.path) as data:
                self.vectors = dict(zip(data["keys"].tolist(), data["vectors"]))

    def documents(self, texts: Sequence[str]) -> np.ndarray:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        todo = list({k: t for k, t in zip(keys, texts) if k not in self.vectors}.items())
        t0 = time.perf_counter()
        for i in range(0, len(todo), 64):
            part = todo[i:i + 64]
            for (k, _), v in zip(part, self.embedder.embed_documents([t for _, t in part])):
                self.vectors[k] = np.asarray(v, dtype=np.float32)
        self.seconds += time.perf_counter() - t0
        self.embedded += len(todo)
        return np.stack([self.vectors[k] for k in keys])

    def save(self) -> None:
        if self.path and self.embedded:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            np.savez(self.path, keys=np.array(list(self.vectors)), vectors=np.stack(list(self.vectors.values())))


def chunk_files(files: Sequence[SourceFile], cfg: ChunkingConfig, counter, embed=None) -> list[tuple[SourceFile, Chunk]]:
    return [(f, c) for f in files for c in chunk_article(f.article_id, f.parsed, cfg, counter, embed)]


class OfflineIndex:
    def __init__(self, chunks: list[tuple[SourceFile, Chunk]], cache: VectorCache):
        # Sorted by chunk id, so a stable sort by distance breaks ties like ORDER BY distance, chunk_id.
        self.chunks = sorted(chunks, key=lambda fc: fc[1].chunk_id)
        self.matrix = _unit(cache.documents([c.embed_text for _, c in self.chunks]))
        self.embedder = cache.embedder

    def rank(self, query: str, pool: int = R.POOL) -> tuple[list[tuple], dict]:
        distance = 1.0 - self.matrix @ _unit(self.embedder.embed_query(query))
        out = []
        for i in np.argsort(distance, kind="stable")[:pool]:
            f, c = self.chunks[i]
            d = float(distance[i])
            out.append(((c.chunk_id, f.article_id, f.title, f.category, f.source_url, c.heading_path, c.chunk_text,
                         c.char_start, c.char_end, d), 1.0 - d))
        return out, {}


def add_budget_metric(rows: list[dict], cases: list[dict], index: OfflineIndex, budget: int = 1000) -> None:
    """``evidence_full@<budget>t``: one passage holds the complete answer within the first ``budget`` tokens read.

    "Evidence in the first five chunks" favours large chunks, which simply show more text; this does not.
    """
    tokens = {c.chunk_id: c.token_count for _, c in index.chunks}
    metrics = {r["query_id"]: r["metrics"] for r in rows if r["answerable"]}
    for case in cases:
        if not case["answerable"]:
            continue
        used, found = 0, False
        for row, _ in index.rank(case["query"], 60)[0]:
            used += tokens[row[0]]
            if used > budget or found:
                break
            found = any(e["article_id"] == row[1] and row[7] <= e["char_start"] and e["char_end"] <= row[8] for e in case["evidence"])
        metrics[case["query_id"]][f"evidence_full@{budget}t"] = float(found)


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def refresh_cases(cases: list[dict], inv: Inventory) -> tuple[list[dict], dict]:
    """Match labels with the articles as they are now: drop removed articles and find every evidence span again."""
    files = {f.article_id: f for f in inv.files}
    out, removed, lost, unusable = [], set(), [], []
    for c in cases:
        relevant = {a: g for a, g in c["relevant"].items() if a in files}
        removed |= set(c["relevant"]) - set(relevant)
        evidence = []
        for ev in c["evidence"]:
            span = find_evidence(files[ev["article_id"]].parsed.normalized_markdown, ev["text"]) if ev["article_id"] in files else None
            if span:
                evidence.append({**ev, "char_start": span[0], "char_end": span[1]})
            else:
                lost.append({"query_id": c["query_id"], "article_id": ev["article_id"], "text": ev["text"]})
        if c["answerable"] and not relevant:
            unusable.append(c["query_id"])
            continue
        out.append({**c, "relevant": relevant, "evidence": evidence})
    total = sum(len(c["evidence"]) for c in cases)
    return out, {"queries": len(cases), "used": len(out), "dropped_queries": unusable, "removed_articles": sorted(removed),
                 "evidence_spans": total, "evidence_spans_found": total - len(lost), "evidence_lost": lost}


def compare(base: list[dict], other: list[dict], keys: Sequence[str] = COMPARE_KEYS) -> dict:
    """Paired bootstrap of (other - base) over the queries both were scored on."""
    a = {r["query_id"]: r["metrics"] for r in base if r["answerable"]}
    b = {r["query_id"]: r["metrics"] for r in other if r["answerable"]}
    out = {}
    for k in keys:
        ids = [q for q in a if q in b and k in a[q] and k in b[q]]
        if ids:
            out[k] = {"n": len(ids), **M.paired_bootstrap_diff([b[q][k] for q in ids], [a[q][k] for q in ids])}
    return out


def typo(query: str) -> str:
    """Swap two neighbouring letters in the two longest words, always the same way for the same query."""
    words = query.split()
    for i in sorted(range(len(words)), key=lambda i: (-len(words[i]), i))[:2]:
        w = words[i]
        if len(w) >= 5 and w.isalpha():
            at = 1 + int(hashlib.sha256(w.encode()).hexdigest(), 16) % (len(w) - 2)
            words[i] = w[:at] + w[at + 1] + w[at] + w[at + 2:]
    return " ".join(words)
