# Retrieval from uploaded documents (2026-12-21)

5 invented documents were generated in every format, run through the upload extractor and searched together with 385 real articles (`minilm`, `hc-v1-t192-o32`, exact search in memory). Questions and relevance labels are synthetic (written by an LLM) and not human-reviewed. The scans were also used while building the OCR step, so their scores are optimistic.

|  | n | nDCG@10 | Recall@5 | Hit@1 | Hit@5 | MRR@10 | Evidence@1 | Evidence@5 | Answers extracted | OCR word accuracy |
|---|---|---|---|---|---|---|---|---|---|---|
| crane-inspection (pdf) | 8 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.875 | 1.000 | 8/8 | – |
| crane-inspection (scan) | 8 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.875 | 1.000 | 8/8 | 1.000 |
| crane-inspection (scan-poor) | 8 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.875 | 1.000 | 8/8 | 0.996 |
| winter-concreting (docx) | 7 | 0.804 | 0.857 | 0.714 | 0.857 | 0.786 | 0.429 | 0.857 | 7/7 | – |
| noise-notice (scan) | 6 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.833 | 1.000 | 6/6 | 1.000 |
| equipment-register (csv) | 8 | 0.640 | 0.750 | 0.375 | 0.750 | 0.562 | 0.125 | 0.125 | 8/8 | – |
| equipment-register (csv, without column headings) | 8 | 0.663 | 0.625 | 0.500 | 0.625 | 0.599 | 0.250 | 0.250 | 8/8 | – |
| rate-card (xlsx) | 8 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.750 | 1.000 | 8/8 | – |
| rate-card (xlsx, without column headings) | 8 | 0.954 | 1.000 | 0.875 | 1.000 | 0.938 | 0.750 | 0.875 | 8/8 | – |
| **All formats** | 53 | 0.920 | 0.943 | 0.868 | 0.943 | 0.906 | 0.679 | 0.849 |  |  |
