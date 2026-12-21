# Retrieval accuracy of the current index (2026-12-21)

Profile `minilm.1110a243.hc-v1-t192-o32`, 385 articles, dev split. Search time p50 20 ms, p95 26 ms (embedding and database, without HTTP).

Labels: 90 of 90 dev questions usable, 85 of 85 answer passages still found in the current articles. Questions and relevance labels are synthetic (written by an LLM) and not human-reviewed.

|  | n | nDCG@10 | Recall@5 | Hit@1 | Hit@5 | MRR@10 | Evidence@1 | Evidence@5 |
|---|---|---|---|---|---|---|---|---|
| search as deployed | 78 | 0.916 | 0.953 | 0.859 | 0.987 | 0.912 | 0.359 | 0.731 |
| exact vector search | 78 | 0.917 | 0.957 | 0.859 | 0.987 | 0.912 | 0.359 | 0.731 |
| keyword search (baseline) | 78 | 0.706 | 0.735 | 0.564 | 0.808 | 0.677 | 0.167 | 0.513 |
| search as deployed, misspelt questions | 78 | 0.688 | 0.737 | 0.538 | 0.795 | 0.653 | 0.192 | 0.564 |

By question type (search as deployed):

| Type | n | Hit@1 | Hit@5 | nDCG@10 |
|---|---|---|---|---|
| abbrev | 3 | 1.000 | 1.000 | 1.000 |
| exact | 27 | 1.000 | 1.000 | 0.985 |
| hardneg | 2 | 1.000 | 1.000 | 0.939 |
| howto | 6 | 0.833 | 1.000 | 0.898 |
| natural | 13 | 0.538 | 1.000 | 0.770 |
| paraphrase | 22 | 0.864 | 1.000 | 0.945 |
| typo | 3 | 0.667 | 0.667 | 0.697 |
| vague | 2 | 1.000 | 1.000 | 0.852 |

Questions without a right article in the top 5: 1

- purchse order aproval → How to add a item from purchase order; Warnings, Alerts & Escalations; Creating a Purchase Order Manually
