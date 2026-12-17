"""Build and verify the versioned retrieval evaluation dataset.

Every relevant article id must exist in the frozen corpus snapshot, and every evidence string
must be found (markup-insensitive) in one of the query's relevant articles; the exact character
span in the normalized Markdown is recorded so chunk-level relevance survives re-chunking.

Splits are made BEFORE any tuning: queries that share a relevant article are grouped
(union-find) so near-duplicate questions about one article family never straddle dev/test.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from kb.content.inventory import Inventory

DATASET_VERSION = "eval_v1"
SPLIT_SEED = "intoaec-eval-v1-seed-20261216"
DEV_FRACTION = 0.40
PROVENANCE = "synthetic: authored by Claude (LLM) from the corpus text on 2026-12-16; NOT human-reviewed"
VALID_TYPES = {"exact", "paraphrase", "natural", "vague", "typo", "abbrev", "howto", "hardneg", "oos"}


class DatasetError(ValueError):
    pass


def _evidence_regex(text: str) -> re.Pattern:
    words = re.findall(r"[A-Za-z0-9]+", text)
    if not words:
        raise DatasetError(f"evidence has no words: {text!r}")
    return re.compile(r"(?<![A-Za-z0-9])" + r"[^A-Za-z0-9]{1,12}".join(map(re.escape, words)) + r"(?![A-Za-z0-9])",
                      re.IGNORECASE)


def find_evidence(md: str, text: str) -> tuple[int, int] | None:
    m = _evidence_regex(text).search(md)
    return (m.start(), m.end()) if m else None


def load_source(path: Path) -> list[dict]:
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DatasetError(f"line {i}: invalid JSON ({exc})") from None
    return rows


def _uf_groups(cases: list[dict]) -> dict[str, str]:
    parent = {c["query_id"]: c["query_id"] for c in cases}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_article: dict[str, str] = {}
    for c in cases:
        for aid in c["relevant"]:
            if aid in by_article:
                a, b = find(c["query_id"]), find(by_article[aid])
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                by_article[aid] = c["query_id"]
    return {q: find(q) for q in parent}


def build(source: list[dict], inv: Inventory) -> tuple[list[dict], dict]:
    files = {f.article_id: f for f in inv.files}
    problems: list[str] = []
    cases: list[dict] = []
    seen_q: set[str] = set()
    for i, row in enumerate(source, 1):
        q = " ".join(str(row.get("q", "")).split())
        qtype = row.get("type")
        rel = {str(k): int(v) for k, v in (row.get("rel") or {}).items()}
        if not q:
            problems.append(f"#{i}: empty query")
            continue
        if q.lower() in seen_q:
            problems.append(f"#{i}: duplicate query {q!r}")
        seen_q.add(q.lower())
        if qtype not in VALID_TYPES:
            problems.append(f"#{i}: invalid type {qtype}")
        answerable = qtype != "oos"
        if answerable and not any(g >= 1 for g in rel.values()):
            problems.append(f"#{i}: answerable query without relevant articles")
        if not answerable and rel:
            problems.append(f"#{i}: out-of-scope query must not have relevant articles")
        for aid, g in rel.items():
            if aid not in files:
                problems.append(f"#{i}: unknown article_id {aid}")
            if g not in (1, 2):
                problems.append(f"#{i}: grade must be 1 or 2")
        evidence = []
        for ev in row.get("ev", []):
            hits = []
            for aid in sorted(rel, key=lambda a: -rel[a]):
                if aid in files:
                    span = find_evidence(files[aid].parsed.normalized_markdown, ev)
                    if span:
                        hits.append({"article_id": aid, "text": ev, "char_start": span[0], "char_end": span[1]})
            if not hits:
                problems.append(f"#{i}: evidence {ev!r} not found in any relevant article of {q!r}")
            evidence.extend(hits)
        if answerable and not evidence:
            problems.append(f"#{i}: no verified evidence for {q!r}")
        primary = [a for a, g in rel.items() if g == 2] or list(rel)
        module = files[primary[0]].category if primary and primary[0] in files else None
        cases.append({
            "query_id": "q" + hashlib.sha256(q.lower().encode()).hexdigest()[:10],
            "query": q,
            "query_type": qtype,
            "answerable": answerable,
            "relevant": rel,
            "evidence": evidence,
            "module": module,
            "provenance": PROVENANCE,
            "review_status": "unreviewed",
        })
    if problems:
        raise DatasetError("dataset verification failed:\n  " + "\n  ".join(problems))

    groups = _uf_groups(cases)
    for c in cases:
        g = groups[c["query_id"]]
        h = int(hashlib.sha256(f"{SPLIT_SEED}|{g}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        c["group"] = g
        c["split"] = "dev" if h < DEV_FRACTION else "test"

    payload = "\n".join(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cases)
    manifest = {
        "dataset_version": DATASET_VERSION,
        "dataset_sha256": hashlib.sha256(payload.encode()).hexdigest(),
        "corpus_manifest_sha256": inv.manifest_sha256,
        "split_seed": SPLIT_SEED,
        "dev_fraction_target": DEV_FRACTION,
        "provenance": PROVENANCE,
        "review_status": "unreviewed (no human review performed yet)",
        "counts": {
            "total": len(cases),
            "answerable": sum(c["answerable"] for c in cases),
            "out_of_scope": sum(not c["answerable"] for c in cases),
            "by_split": dict(Counter(c["split"] for c in cases)),
            "by_split_answerable": dict(Counter(c["split"] for c in cases if c["answerable"])),
            "by_type": dict(Counter(c["query_type"] for c in cases)),
            "groups": len(set(groups.values())),
            "relevance_judgments": sum(len(c["relevant"]) for c in cases),
            "evidence_spans": sum(len(c["evidence"]) for c in cases),
        },
    }
    return cases, manifest


def write(cases: list[dict], manifest: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "dataset.jsonl").write_text(
        "\n".join(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def load_dataset(out_dir: Path, split: str | None = None) -> tuple[list[dict], dict]:
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    lines = (out_dir / "dataset.jsonl").read_text(encoding="utf-8").splitlines()
    cases = [json.loads(l) for l in lines if l.strip()]
    payload = "\n".join(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in cases)
    if hashlib.sha256(payload.encode()).hexdigest() != manifest["dataset_sha256"]:
        raise DatasetError("dataset.jsonl does not match its manifest checksum (was it edited?)")
    if split and split != "all":
        cases = [c for c in cases if c["split"] == split]
    return cases, manifest
