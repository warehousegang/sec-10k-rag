| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [fixed] | 0.287 | 0.385 | 0.533 | 0.197 | 0.227 | 0.098 | 0.867 | 0.343 | 66 |
| dense [structured_nohdr] | 0.303 | 0.361 | 0.426 | 0.209 | 0.237 | 0.131 | 0.787 | 0.325 | 97 |
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 8 |
| dense + filters [fixed] | 0.467 | 0.574 | 0.697 | 0.339 | 0.376 | 0.213 | 1.000 | 0.993 | 16 |
| dense + filters [structured_nohdr] | 0.410 | 0.533 | 0.607 | 0.313 | 0.357 | 0.197 | 1.000 | 0.992 | 20 |
| dense + filters [structured] | 0.516 | 0.713 | 0.828 | 0.417 | 0.474 | 0.295 | 1.000 | 0.992 | 9 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [fixed] | 0.286 | 0.714 | 0.357 | 0.350 |
| dense [structured_nohdr] | 0.071 | 0.571 | 0.500 | 0.350 |
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| dense + filters [fixed] | 0.571 | 0.714 | 0.429 | 0.575 |
| dense + filters [structured_nohdr] | 0.214 | 0.857 | 0.571 | 0.525 |
| dense + filters [structured] | 0.500 | 1.000 | 0.429 | 0.750 |
