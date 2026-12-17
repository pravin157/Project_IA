# Retrieval benchmark protocol — eval_v1

Written on 2026-12-16 **before any retrieval results were computed**. Changing it after looking at
test results requires a new versioned protocol (eval_v2), not an edit.

## Frozen inputs

- Corpus: `content/help-articles` (384 approved articles), corpus manifest sha256 recorded in
  `manifest.json` and in every result file. The benchmark refuses to run if the corpus changed.
- Queries: `queries_source.jsonl` → verified/frozen `dataset.jsonl` (sha256 in `manifest.json`).
  156 answerable + 20 out-of-scope queries, written by Claude (an LLM) from the corpus text.
  **Synthetic and provisional; not human-reviewed.** Every relevant article id and every evidence
  span was machine-verified against the source text; relevance completeness was not verified.
- Split: grouped by shared relevant articles (union-find), hashed with a fixed seed into dev/test
  before any run. Dev is used for every choice; test is evaluated once with the locked configuration.
- All approved articles stay indexed for both splits (the holdout concerns queries, not documents).

## Retrieval protocol

- Article-level evaluation: retrieve the top 200 chunks, keep the best chunk per article, cut at 10.
- Evidence-level evaluation: a chunk counts when it belongs to a relevant article and its source span
  overlaps a verified evidence span (chunk-config independent).
- Model ranking uses exact pgvector search (`<=>`, cosine) inside PostgreSQL, same corpus, chunks,
  queries, filters and cut-offs for every model; model-specific prefixes per model card.
- Lexical baseline: PostgreSQL FTS (`english` config), OR-of-lexemes query, `ts_rank_cd`.
- Hybrid (ablation): reciprocal rank fusion, k = 60, equal weights, over the two top-200 chunk lists.

## Metrics

HitRate/Recall/Precision@{1,3,5,10}, MRR@10, nDCG@10 (graded, gain 2^g−1), evidence hit@k, with
95 % bootstrap CIs (2,000 resamples, seed 42). Latency p50/p95 over 3 repetitions after 5 warm-up
queries; DB time measured around the real SQL round trip.

## Selection rule (decided now)

1. Primary metric: dev nDCG@10 (article level).
2. A candidate is *near-equivalent* to the best when the paired bootstrap 95 % CI of the per-query
   nDCG@10 difference contains 0 **and** its Recall@5 is within 0.05 of the best.
3. Among near-equivalent candidates choose the lowest p95 end-to-end latency, then the smaller model.
4. Stage B (chunk sweep: 128/16, 192/32, 224/40, 384/64 where the model context allows) applies
   the same rule to the Stage-A winner(s) on dev. Ablations (no heading enrichment, hybrid RRF) are
   reported; hybrid is adopted only if it beats the vector winner by the same rule.
5. Stage C decides exact vs. HNSW: use HNSW only if ANN recall@10 ≥ 0.98 vs. exact on dev and it
   lowers DB latency; otherwise keep exact search (expected for a corpus of this size).
6. The locked configuration is written to `benchmarks/locked_config.json`, then Stage D runs once
   on test with the lexical baseline and the other models as comparators.

If uncertainty intervals overlap so that no candidate is clearly better, the recommendation is
reported as provisional.
