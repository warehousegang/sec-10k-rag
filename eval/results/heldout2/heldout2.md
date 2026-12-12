| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.862 | 0.862 | 0.931 | 0.634 | 0.683 | 0.483 | 0.948 | 0.479 | 15 |
| dense + filters [structured] | 0.793 | 0.793 | 0.931 | 0.629 | 0.662 | 0.517 | 0.955 | 0.745 | 14 |
| hybrid + filters [structured] | 0.690 | 0.793 | 0.931 | 0.574 | 0.619 | 0.448 | 0.969 | 0.748 | 14 |
| hybrid + filters + rerank:minilm [structured] | 0.810 | 0.897 | 0.931 | 0.652 | 0.702 | 0.517 | 0.983 | 0.800 | 1674 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.810 | 0.897 | 0.931 | 0.653 | 0.703 | 0.517 | 0.983 | 0.800 | 1485 |

| recall@10 | comparison (n=1) | factual (n=3) | numeric (n=25) |
|---|---:|---:|---:|
| dense [structured] | 1.000 | 0.667 | 0.880 |
| dense + filters [structured] | 1.000 | 1.000 | 0.760 |
| hybrid + filters [structured] | 1.000 | 1.000 | 0.760 |
| hybrid + filters + rerank:minilm [structured] | 1.000 | 1.000 | 0.880 |
| hybrid + filters + decompose + rerank:minilm [structured] | 1.000 | 1.000 | 0.880 |
