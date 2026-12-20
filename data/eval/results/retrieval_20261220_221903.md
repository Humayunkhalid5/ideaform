# Retrieval comparison (40 labelled queries, KB-A + KB-B)

| Mode | Precision@5 | Recall@10 | MRR | nDCG@10 | ms/query |
| --- | --- | --- | --- | --- | --- |
| keyword | 0.405 | 0.672 | 0.726 | 0.497 | 92 |
| vector | 0.500 | 0.686 | 0.792 | 0.592 | 8 |
| hybrid | 0.500 | 0.720 | 0.758 | 0.583 | 93 |
| hybrid+rerank | 0.520 | 0.759 | 0.875 | 0.621 | 2165 |

Models: word2vec-scratch-384-b97420d889c1 (vectors), cross-encoder/ms-marco-MiniLM-L-6-v2 (reranker).
Generated 2026-12-20 22:19 by scripts/eval_retrieval.py.
