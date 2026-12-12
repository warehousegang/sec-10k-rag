| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.667 | 0.717 | 0.783 | 0.413 | 0.465 | 0.267 | 1.000 | 0.537 | 10 |
| dense + filters [structured] | 0.633 | 0.700 | 0.850 | 0.473 | 0.503 | 0.333 | 1.000 | 0.877 | 8 |
| hybrid + filters [structured] | 0.600 | 0.700 | 0.800 | 0.466 | 0.510 | 0.300 | 1.000 | 0.873 | 10 |
| hybrid + filters + rerank:minilm [structured] | 0.583 | 0.750 | 0.900 | 0.500 | 0.545 | 0.367 | 1.000 | 0.873 | 1529 |

| recall@10 | comparison (n=3) | factual (n=5) | multi_hop (n=1) | numeric (n=21) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.500 | 1.000 | 0.000 | 0.714 |
| dense + filters [structured] | 0.500 | 1.000 | 0.500 | 0.667 |
| hybrid + filters [structured] | 0.667 | 1.000 | 0.000 | 0.667 |
| hybrid + filters + rerank:minilm [structured] | 0.667 | 1.000 | 0.500 | 0.714 |
