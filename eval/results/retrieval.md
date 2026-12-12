| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense[fixed] | 0.287 | 0.385 | 0.533 | 0.197 | 0.227 | 0.098 | 0.867 | 0.343 | 9 |
| dense[structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 16 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense[fixed] | 0.286 | 0.714 | 0.357 | 0.350 |
| dense[structured] | 0.214 | 0.857 | 0.429 | 0.575 |
