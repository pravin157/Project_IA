"""Retrieval metrics (pure functions, hand-verified in tests).

Conventions
-----------
* Article level: the ranked list is deduplicated by article (best chunk per article) BEFORE cut-off,
  so several chunks of one article cannot inflate recall.
* A result is relevant when its judged grade >= 1. Unjudged results count as non-relevant
  (judgments are incomplete; reported separately as "unjudged@k").
* Precision@k uses k as denominator even when fewer than k results were returned.
* nDCG@10 uses graded gains (2^g - 1) and the ideal ranking of all judged grades.
* Evidence (chunk) level: a chunk is relevant when it belongs to a relevant article and its
  [char_start, char_end) overlaps an evidence span recorded for that article.
"""
from __future__ import annotations

import math
import random
from typing import Iterable, Sequence

KS = (1, 3, 5, 10)


def dedupe(items: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def hit_at_k(ranked: Sequence[str], rel: dict[str, int], k: int) -> float:
    return 1.0 if any(rel.get(x, 0) >= 1 for x in ranked[:k]) else 0.0


def recall_at_k(ranked: Sequence[str], rel: dict[str, int], k: int) -> float:
    total = sum(1 for g in rel.values() if g >= 1)
    if total == 0:
        return 0.0
    return len({x for x in ranked[:k] if rel.get(x, 0) >= 1}) / total


def precision_at_k(ranked: Sequence[str], rel: dict[str, int], k: int) -> float:
    return sum(1 for x in dedupe(ranked[:k]) if rel.get(x, 0) >= 1) / k


def mrr_at_k(ranked: Sequence[str], rel: dict[str, int], k: int = 10) -> float:
    for i, x in enumerate(ranked[:k], 1):
        if rel.get(x, 0) >= 1:
            return 1.0 / i
    return 0.0


def dcg(grades: Sequence[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 1) for i, g in enumerate(grades, 1))


def ndcg_at_k(ranked: Sequence[str], rel: dict[str, int], k: int = 10) -> float:
    seen, gains = set(), []
    for x in ranked[:k]:
        gains.append(0 if x in seen else rel.get(x, 0))
        seen.add(x)
    ideal = dcg(sorted((g for g in rel.values() if g > 0), reverse=True)[:k])
    return dcg(gains) / ideal if ideal > 0 else 0.0


def unjudged_at_k(ranked: Sequence[str], rel: dict[str, int], k: int) -> int:
    return sum(1 for x in ranked[:k] if x not in rel)


def article_metrics(ranked_articles: Sequence[str], rel: dict[str, int]) -> dict:
    r = dedupe(ranked_articles)
    m = {}
    for k in KS:
        m[f"hit@{k}"] = hit_at_k(r, rel, k)
        m[f"recall@{k}"] = recall_at_k(r, rel, k)
        m[f"precision@{k}"] = precision_at_k(r, rel, k)
    m["mrr@10"] = mrr_at_k(r, rel, 10)
    m["ndcg@10"] = ndcg_at_k(r, rel, 10)
    m["strict_hit@1"] = 1.0 if r[:1] and rel.get(r[0], 0) == 2 else 0.0
    m["unjudged@10"] = unjudged_at_k(r, rel, 10)
    m["returned"] = min(len(r), 10)
    return m


def chunk_is_evidence(article_id: str, char_start: int, char_end: int, evidence: list[dict]) -> bool:
    return any(e["article_id"] == article_id and char_start < e["char_end"] and e["char_start"] < char_end
               for e in evidence)


def evidence_metrics(ranked_chunks: Sequence[tuple[str, int, int]], evidence: list[dict]) -> dict:
    """ranked_chunks: (article_id, char_start, char_end) in rank order (not deduplicated)."""
    flags = [chunk_is_evidence(a, s, e, evidence) for a, s, e in ranked_chunks]
    m = {f"evidence_hit@{k}": 1.0 if any(flags[:k]) else 0.0 for k in KS}
    first = next((i for i, f in enumerate(flags[:10], 1) if f), None)
    m["evidence_mrr@10"] = 1.0 / first if first else 0.0
    return m


def ann_recall_at_k(ann: Sequence[str], exact: Sequence[str], k: int) -> float:
    if k <= 0:
        raise ValueError("k must be positive")
    truth = set(exact[:k])
    if not truth:
        return 1.0
    return len(truth & set(ann[:k])) / len(truth)


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def bootstrap_ci(values: Sequence[float], n: int = 2000, seed: int = 42, alpha: float = 0.05) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    m = len(values)
    stats = sorted(sum(values[rng.randrange(m)] for _ in range(m)) / m for _ in range(n))
    return stats[int(n * alpha / 2)], stats[int(n * (1 - alpha / 2)) - 1]


def paired_bootstrap_diff(a: Sequence[float], b: Sequence[float], n: int = 2000, seed: int = 42) -> dict:
    if len(a) != len(b) or not a:
        raise ValueError("paired samples must have equal non-zero length")
    diffs = [x - y for x, y in zip(a, b)]
    lo, hi = bootstrap_ci(diffs, n, seed)
    return {"mean_diff": mean(diffs), "ci95": [lo, hi], "significant": not (lo <= 0 <= hi)}


def percentile(xs: Sequence[float], p: float) -> float:
    if not xs:
        return float("nan")
    s = sorted(xs)
    idx = (len(s) - 1) * p / 100
    lo, hi = math.floor(idx), math.ceil(idx)
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def aggregate(per_query: list[dict], keys: Sequence[str], with_ci: bool = True) -> dict:
    out = {"n": len(per_query)}
    for k in keys:
        vals = [q[k] for q in per_query if k in q]
        out[k] = mean(vals)
        if with_ci and vals:
            out[k + "_ci95"] = list(bootstrap_ci(vals))
    return out
