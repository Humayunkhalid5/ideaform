# Retrieval comparison (40 labelled queries, KB-A + KB-B)

| Mode | Precision@5 | Recall@10 | MRR | nDCG@10 | ms/query |
| --- | --- | --- | --- | --- | --- |
| keyword | 0.405 | 0.672 | 0.726 | 0.497 | 189 |
| vector | 0.545 | 0.779 | 0.874 | 0.647 | 542 |
| hybrid | 0.520 | 0.820 | 0.866 | 0.647 | 89 |
| hybrid+rerank | 0.545 | 0.841 | 0.950 | 0.685 | 2440 |

Models: sentence-transformers/all-MiniLM-L6-v2 (vectors), cross-encoder/ms-marco-MiniLM-L-6-v2 (reranker).
Generated 2026-12-14 03:40 by scripts/eval_retrieval.py.
