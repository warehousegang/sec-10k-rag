| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 8 |
| bm25 [structured] | 0.295 | 0.402 | 0.492 | 0.251 | 0.276 | 0.197 | 0.805 | 0.425 | 3 |
| hybrid [structured] | 0.451 | 0.533 | 0.721 | 0.308 | 0.350 | 0.180 | 0.954 | 0.502 | 10 |
| dense + filters [structured] | 0.516 | 0.713 | 0.828 | 0.417 | 0.474 | 0.295 | 1.000 | 0.992 | 10 |
| hybrid + filters [structured] | 0.541 | 0.705 | 0.844 | 0.409 | 0.471 | 0.262 | 1.000 | 0.993 | 10 |
| hybrid + filters + decompose [structured] | 0.533 | 0.689 | 0.811 | 0.420 | 0.471 | 0.279 | 1.000 | 0.992 | 10 |
| hybrid + rerank:minilm [structured] | 0.508 | 0.647 | 0.779 | 0.395 | 0.439 | 0.262 | 0.971 | 0.523 | 1574 |
| dense + filters + rerank:minilm [structured] | 0.623 | 0.746 | 0.869 | 0.498 | 0.537 | 0.361 | 1.000 | 0.890 | 1738 |
| hybrid + filters + rerank:minilm [structured] | 0.615 | 0.746 | 0.910 | 0.509 | 0.542 | 0.361 | 1.000 | 0.910 | 1800 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.615 | 0.746 | 0.910 | 0.497 | 0.534 | 0.328 | 1.000 | 0.903 | 1944 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| bm25 [structured] | 0.214 | 0.714 | 0.286 | 0.400 |
| hybrid [structured] | 0.214 | 1.000 | 0.286 | 0.550 |
| dense + filters [structured] | 0.500 | 1.000 | 0.429 | 0.750 |
| hybrid + filters [structured] | 0.714 | 1.000 | 0.429 | 0.700 |
| hybrid + filters + decompose [structured] | 0.643 | 1.000 | 0.357 | 0.700 |
| hybrid + rerank:minilm [structured] | 0.286 | 1.000 | 0.643 | 0.650 |
| dense + filters + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
| hybrid + filters + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
