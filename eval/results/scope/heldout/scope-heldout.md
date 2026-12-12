| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.667 | 0.700 | 0.783 | 0.410 | 0.458 | 0.267 | 1.000 | 0.537 | 18 |
| hybrid + filters + rerank:minilm [structured] | 0.650 | 0.817 | 0.967 | 0.544 | 0.595 | 0.400 | 1.000 | 0.913 | 1364 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.617 | 0.767 | 0.933 | 0.360 | 0.442 | 0.133 | 1.000 | 0.667 | 1316 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.617 | 0.717 | 0.950 | 0.382 | 0.443 | 0.167 | 1.000 | 0.683 | 2067 |

| recall@10 | comparison (n=3) | factual (n=5) | multi_hop (n=1) | numeric (n=21) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.333 | 1.000 | 0.000 | 0.714 |
| hybrid + filters + rerank:minilm [structured] | 0.667 | 1.000 | 0.500 | 0.809 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.667 | 0.800 | 0.000 | 0.809 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.500 | 0.800 | 0.000 | 0.762 |
