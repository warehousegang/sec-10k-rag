| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.862 | 0.862 | 0.931 | 0.634 | 0.683 | 0.483 | 0.945 | 0.476 | 366 |
| hybrid + filters + rerank:minilm [structured] | 0.810 | 0.897 | 0.931 | 0.652 | 0.702 | 0.517 | 0.983 | 0.800 | 1458 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.810 | 0.879 | 0.966 | 0.551 | 0.625 | 0.345 | 0.983 | 0.559 | 1322 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.845 | 0.914 | 0.966 | 0.573 | 0.650 | 0.379 | 1.000 | 0.634 | 2227 |

| recall@10 | comparison (n=1) | factual (n=3) | numeric (n=25) |
|---|---:|---:|---:|
| dense [structured] | 1.000 | 0.667 | 0.880 |
| hybrid + filters + rerank:minilm [structured] | 1.000 | 1.000 | 0.880 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.500 | 1.000 | 0.880 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.500 | 1.000 | 0.920 |
