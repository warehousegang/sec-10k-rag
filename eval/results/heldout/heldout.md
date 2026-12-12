| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.667 | 0.717 | 0.783 | 0.413 | 0.465 | 0.267 | 1.000 | 0.537 | 24 |
| dense + filters [structured] | 0.667 | 0.733 | 0.917 | 0.508 | 0.536 | 0.367 | 1.000 | 0.910 | 16 |
| hybrid + filters [structured] | 0.633 | 0.733 | 0.833 | 0.483 | 0.532 | 0.300 | 1.000 | 0.907 | 12 |
| hybrid + filters + rerank:minilm [structured] | 0.650 | 0.817 | 0.967 | 0.544 | 0.595 | 0.400 | 1.000 | 0.913 | 1603 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.667 | 0.817 | 0.933 | 0.523 | 0.585 | 0.367 | 1.000 | 0.897 | 1799 |

| recall@10 | comparison (n=3) | factual (n=5) | multi_hop (n=1) | numeric (n=21) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.500 | 1.000 | 0.000 | 0.714 |
| dense + filters [structured] | 0.500 | 1.000 | 0.500 | 0.714 |
| hybrid + filters [structured] | 0.667 | 1.000 | 0.000 | 0.714 |
| hybrid + filters + rerank:minilm [structured] | 0.667 | 1.000 | 0.500 | 0.809 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.667 | 1.000 | 0.500 | 0.809 |
