| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 130 |
| dense + filters [structured] | 0.516 | 0.713 | 0.828 | 0.417 | 0.474 | 0.295 | 1.000 | 0.992 | 17 |
| hybrid + filters [structured] | 0.541 | 0.705 | 0.844 | 0.409 | 0.471 | 0.262 | 1.000 | 0.993 | 11 |
| hybrid + filters + rerank:minilm [structured] | 0.615 | 0.746 | 0.910 | 0.509 | 0.542 | 0.361 | 1.000 | 0.910 | 1788 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.615 | 0.746 | 0.910 | 0.497 | 0.534 | 0.328 | 1.000 | 0.903 | 1855 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| dense + filters [structured] | 0.500 | 1.000 | 0.429 | 0.750 |
| hybrid + filters [structured] | 0.714 | 1.000 | 0.429 | 0.700 |
| hybrid + filters + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
