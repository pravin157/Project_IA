# Embedding models (2026-12-20)

The same 2301 chunks (`hc-v1-t192-o32`), exact search in memory. Differences against MiniLM are paired bootstrap means with 95 % intervals; * = the interval excludes zero.

Labels: 90 of 90 dev questions usable, 85 of 85 answer passages still found in the current articles. Questions and relevance labels are synthetic (written by an LLM) and not human-reviewed.

|  | n | nDCG@10 | Recall@5 | Hit@1 | Hit@5 | MRR@10 | Evidence@1 | Evidence@5 | Dimensions | Vectors MB | Δ nDCG@10 | Δ Evidence@5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| minilm | 78 | 0.917 | 0.957 | 0.859 | 0.987 | 0.912 | 0.359 | 0.731 | 384 | 3.4 | – | – |
| bge-small | 78 | 0.904 | 0.959 | 0.833 | 0.987 | 0.898 | 0.397 | 0.769 | 384 | 3.4 | -0.013 [-0.051, +0.024] | +0.038 [-0.038, +0.115] |
