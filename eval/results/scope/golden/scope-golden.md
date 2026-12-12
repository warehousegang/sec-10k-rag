| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.402 | 0.549 | 0.730 | 0.312 | 0.352 | 0.197 | 0.993 | 0.533 | 10 |
| hybrid + filters + rerank:minilm [structured] | 0.615 | 0.746 | 0.910 | 0.509 | 0.542 | 0.361 | 1.000 | 0.910 | 1358 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.549 | 0.730 | 0.893 | 0.445 | 0.492 | 0.295 | 1.000 | 0.707 | 1334 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.598 | 0.746 | 0.885 | 0.473 | 0.518 | 0.328 | 1.000 | 0.818 | 2174 |

| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| hybrid + filters + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
| hybrid + soft-filters + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.750 |
| hybrid + llm-scope + rerank:minilm [structured] | 0.429 | 1.000 | 0.643 | 0.775 |
