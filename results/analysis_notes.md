## Recommendation (provisional)

**Use `all-MiniLM-L6-v2` (rev `1110a243`), heading-aware chunks of 192 tokens with 32 overlap and the
title/heading header (`hc-v1-t192-o32`), cosine distance, and a pgvector HNSW index (m=16,
ef_construction=64) queried with `hnsw.ef_search = 40`.** The profile `minilm.1110a243.hc-v1-t192-o32` is
the active profile in `intoaec_kb`.

Why this configuration:

- **Relevance.** On the held-out test split (78 answerable queries, run once) the locked system scored
  nDCG@10 0.952, Recall@5 0.953, Hit@1 0.923 and evidence-hit@5 0.872. That is the same as MiniLM exact search,
  so ANN at ef40 lost nothing measurable on test.
- **Statistically near-equivalent alternatives.** bge-small (Δ −0.001) and e5-base (Δ +0.015, 95% CI
  [−0.014, +0.044]) are not significantly different from the locked system. Under the pre-registered rule
  (`benchmarks/eval_v1/protocol.md`), near-equivalent systems are separated by latency and then by model size.
  MiniLM is the smallest (90.9 MB of weights vs. 133.5 / 438 MB) and the fastest to embed (17.8 chunks/s vs.
  8.4 / 3.1 on this CPU).
- **Lexical baseline.** PostgreSQL FTS is significantly worse on test (Δ nDCG@10 −0.198, CI [−0.259, −0.137]).
  It fails mostly on paraphrased, natural-language and misspelled queries.
- **Hybrid.** RRF (k=60) of MiniLM and FTS did not help. It was significantly worse on dev (−0.051) and
  non-significantly worse on test (−0.029, CI [−0.067, +0.005]). FTS adds noise more often than it rescues a miss.
- **The header matters.** Removing the title/heading header from chunk inputs (`-nh` ablation) cost
  −0.035 nDCG@10 on dev, a significant drop.
- **HNSW vs. exact.** HNSW at ef40 has ANN recall@10 of 0.987 against exact search (pre-registered threshold ≥ 0.98)
  and a lower DB time. At only 2,285 vectors, the index is a latency choice rather than a necessity.

If the evaluation labels are later reviewed by a person and e5-base keeps its +0.015 lead, switching is
cheap: the e5 profile is already ingested and `activate-profile` swaps it in. The cost is about 3× slower
query embedding (test p95 678 ms vs. 47 ms end to end) and 4.8× larger weights.

## Post-benchmark fix: exact-path latency

The Stage A–D tables report exact-search latencies of about 200–290 ms. That figure came from a query-plan
problem, not from vector math. The original exact query joined `published_chunks` first. The planner
estimated 29 rows where there were about 11,000 (published chunks across all five chunking configs) and
probed `chunk_embeddings` once per published chunk (`EXPLAIN ANALYZE`: 282 ms, 42k buffer hits).

The query now scores only the profile's rows in a materialized CTE and joins afterwards. Rankings are
identical (checked on 20 queries, and the full test suite passes). Re-measured on **dev** after the fix
(`results/postfix_latency_dev.json`, 90 queries × 3 reps):

| system | e2e p50 ms | e2e p95 ms | DB p50 ms |
|---|---|---|---|
| MiniLM exact (fixed query) | 64.9 | 120.2 | 36.5 |
| MiniLM HNSW ef40 (locked) | 31.1 | 49.2 | 4.6 |

The locked choice does not change: HNSW is still about 8× faster in the database. The exact-path latencies in
the Stage A–D tables are pre-fix numbers, and the test split was **not** re-run.

## Failure analysis (locked system, test split)

Only 6 of 78 answerable test queries missed at rank 1. In 5 of them the best article was at rank 2 or 3:

| type | query | rank-1 returned | expected (grade 2) |
|---|---|---|---|
| exact | what is under the Design & Estimates and Financial tabs of a client | Exploring the Client overview | Category Navigation Tabs in Client (rank 3) |
| exact | what does net balance mean in bills and expenses | Record Received Payments in Bills & Expenses | Bills & Expenses Ledger and Summary Cards (rank 2) |
| natural | how much wage does each worker get | Manage Workers – Add and Manage Your Team | Wage Summary Panel (rank 2) |
| paraphrase | invite a team member to my organisation | Roles and Teams | Inviting Users to Your Organization (rank 2) |
| paraphrase | set my available time slots for meetings | Schedule Meeting | Calendar Availability (rank 2) |
| vague | money stuff for my project | Add and Manage Expenses in Bills & Expenses | ledger / invoice / summary-card articles |

These misses come from **neighbouring articles in the same module** that share most of their vocabulary.
Expense vs. ledger, workers vs. wages and meetings vs. availability are typical pairs. The vague query has no
single right answer. A reranker, or showing the top 3 articles instead of 1, would cover all of them.

Dev failures at hit@3 (Stage A, MiniLM) follow the same pattern. Three are listed in the table below; two
more are the proposal-analytics query and the employee hand-over query.

| type | query | note |
|---|---|---|
| natural | when does a purchase order need approval | PO approval content is spread across several PO articles |
| howto | create a new schedule | "schedule" is overloaded (project schedule vs. calendar vs. meeting) |
| typo | purchse order aproval | two misspellings in a short query; typo queries were the weakest type for every system |

**By query type (nDCG@10).** On dev, typo queries were the weakest type for every system: lexical 0.38,
bge 0.55, e5 0.60, MiniLM 0.70. The grouped split put **all typo queries in dev, so the test split has none**,
and test results say nothing about typo robustness. On test, vague queries were the weakest type: lexical 0.29,
MiniLM 0.35, bge 0.51, e5 0.62. Most of e5's non-significant +0.015 lead on test comes from vague and
paraphrase queries (MiniLM 0.95 vs. e5 1.00).

**Paraphrase successes (locked hit@1, lexical miss in top 3):**

- "proposal accepted, now bill the client without retyping" → *Convert Proposal to Invoice*
- "see if the client opened my estimate" → *Estimate Analytics*
- "add public holidays so the schedule skips them" → *Working Days*
- "change the colour theme of the app" → *Theme Setting*
- "change currency and date format" → *Localization*
- "write notes on a lead" → *Notes*
- "import clients using the template file" → *Client management – upload client*

**Out-of-scope detection is not solved.** On test, the locked system's top-1 cosine score for OOS queries
ranges 0.17–0.63, while the lowest answerable top-1 is 0.47. The two ranges overlap, as they did on dev, so
**no "no answer" threshold is recommended**. The search API returns scores, and any refusal policy needs its
own labelled data.

## Limitations

- **Labels are synthetic and not reviewed by a person.** The 176 queries, the graded relevance and the
  evidence spans were written by the assistant from the article text (`benchmarks/eval_v1/queries_source.jsonl`).
  They were not checked by a human or by IntoAEC users. Absolute scores are probably optimistic, because query
  wording follows article wording more closely than real user queries do.
- **Incomplete judgments.** On average about 8.6 of the top-10 results per query are unjudged. They are
  treated as non-relevant, so precision@k is a lower bound.
- **Split imbalance.** The test split contains no typo queries (see above). A future dataset version should
  stratify the split by query type as well as by article group.
- **Small test set.** With 78 answerable test queries, CIs are about ±0.03 nDCG. Differences between the three
  models are below what this set can resolve.
- **e5-base was excluded from the Stage B chunk sweep** for compute cost (729 s per ingest on CPU). It was
  evaluated only at t192.
- **Latency was measured on a single Windows laptop CPU** with no load and the OS page cache warm. Resident-memory
  (RSS) differences between models measured inside one process are unreliable (shared torch runtime) and are
  not used for any decision.
- **Image descriptions are derived from surrounding text**, not from vision models
  (`needs_review = true`). None of the 2,133 images had alt text.
