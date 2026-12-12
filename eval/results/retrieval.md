| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 7 |
| bm25 [structured] | 0.295 | 0.402 | 0.492 | 0.251 | 0.276 | 0.197 | 0.805 | 0.425 | 2 |
| hybrid [structured] | 0.451 | 0.533 | 0.721 | 0.308 | 0.350 | 0.180 | 0.954 | 0.502 | 8 |
| dense + filters [structured] | 0.516 | 0.713 | 0.828 | 0.417 | 0.474 | 0.295 | 1.000 | 0.992 | 8 |
| hybrid + filters [structured] | 0.533 | 0.705 | 0.820 | 0.405 | 0.470 | 0.262 | 1.000 | 0.993 | 9 |
| hybrid + filters + decompose [structured] | 0.533 | 0.689 | 0.795 | 0.418 | 0.470 | 0.279 | 1.000 | 0.992 | 9 |
| hybrid + rerank:minilm [structured] | 0.508 | 0.647 | 0.779 | 0.395 | 0.439 | 0.262 | 0.971 | 0.523 | 1416 |
| dense + filters + rerank:minilm [structured] | 0.639 | 0.770 | 0.877 | 0.527 | 0.566 | 0.393 | 1.000 | 0.992 | 1511 |
| hybrid + filters + rerank:minilm [structured] | 0.631 | 0.770 | 0.918 | 0.533 | 0.569 | 0.393 | 1.000 | 0.992 | 1458 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.631 | 0.770 | 0.918 | 0.524 | 0.562 | 0.361 | 1.000 | 0.992 | 1590 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| bm25 [structured] | 0.214 | 0.714 | 0.286 | 0.400 |
| hybrid [structured] | 0.214 | 1.000 | 0.286 | 0.550 |
| dense + filters [structured] | 0.500 | 1.000 | 0.429 | 0.750 |
| hybrid + filters [structured] | 0.714 | 1.000 | 0.429 | 0.700 |
| hybrid + filters + decompose [structured] | 0.643 | 1.000 | 0.357 | 0.700 |
| hybrid + rerank:minilm [structured] | 0.286 | 1.000 | 0.643 | 0.650 |
| dense + filters + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
| hybrid + filters + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
