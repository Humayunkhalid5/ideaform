# Retrieval comparison (40 labelled queries, KB-A + KB-B)

| Mode | Precision@5 | Recall@10 | MRR | nDCG@10 | ms/query |
| --- | --- | --- | --- | --- | --- |
| keyword | 0.345 | 0.619 | 0.703 | 0.445 | 69 |
| vector | 0.485 | 0.717 | 0.889 | 0.597 | 1669 |
| hybrid | 0.480 | 0.718 | 0.923 | 0.596 | 1089 |
| hybrid+rerank | 0.470 | 0.723 | 0.975 | 0.614 | 4816 |

Models: sentence-transformers/all-MiniLM-L6-v2 (vectors), cross-encoder/ms-marco-MiniLM-L-6-v2 (reranker).
Generated 2026-12-13 14:35 by scripts/eval_retrieval.py.
