# LLM-decided scope: results

Run 2026-12-12 on the restored structured index, following [PLAN.md](PLAN.md) unchanged.
All variants use hybrid search + MiniLM reranking except `dense`. Intervals are paired
bootstrap 95% (10,000 resamples, seed 0) against the current default (rule scope, hard
year filter).

## recall@10 and MRR

| Set | n | Rules (default) | Soft-filter control | Haiku scope | Haiku − rules, recall@10 | Haiku − rules, MRR |
|---|---:|---:|---:|---:|---|---|
| heldout2 (held-out) | 29 | 0.897 / 0.652 | 0.879 / 0.551 | 0.914 / 0.573 | +0.017 [−0.05, +0.10] | −0.079 [−0.16, −0.01] |
| golden (dev) | 61 | 0.746 / 0.509 | 0.730 / 0.445 | 0.746 / 0.473 | +0.000 [+0.00, +0.00] | −0.036 [−0.07, −0.01] |
| heldout (dev) | 30 | 0.817 / 0.545 | 0.767 / 0.360 | 0.717 / 0.382 | −0.100 [−0.20, −0.02] | −0.163 [−0.26, −0.08] |
| pooled dev | 91 | 0.769 | 0.742 | 0.736 | −0.033 | |

Cells are recall@10 / MRR. Haiku scope cost about $0.0001 per question
(`claude-haiku-5-5`, 120 calls, $0.008 in total) and added ~800 ms p50 latency
(2.2 s vs 1.4 s per query, dominated by the API round trip).

## Decision

The rule was: adopt LLM scope only if its mean recall@10 is not lower than the default on
heldout2 **and** on the pooled dev sets. It is higher on heldout2 (+0.017, interval spans 0:
no measurable difference) but lower on pooled dev (0.736 vs 0.769). **Rule scope stays the
default.** MRR is lower for Haiku scope on every set, with intervals that exclude 0.

## Why

Six questions changed. Haiku won one: "How much natural gas is Chevron committed to deliver
from 2024 through 2026" — the years describe the fact, not the report, which is exactly the
rule failure PLAN.md was written about. It lost five, all the same way: a question that says
"in 2024" gets `year_certainty: likely` rather than `certain`, because the next year's
report also discusses 2024. The year then only *prefers* filings instead of filtering, and
the 2023 and 2025 reports crowd the evidence out of the top 10. The soft-filter control
loses MRR in the same way without any model, so most of the MRR cost is "soft years", not
the LLM.

Some of those losses retrieve the same sentence from the following year's report, which
the evidence matcher (right ticker *and* fiscal year) scores as a miss. Rescoring with a
year-agnostic matcher (the evidence quote anywhere in the top 10) narrows the gaps but does
not flip the decision:

| Set | Rules | Soft control | Haiku scope |
|---|---:|---:|---:|
| golden | 0.746 | 0.738 | 0.746 |
| heldout | 0.817 | 0.800 | 0.783 |
| heldout2 | 0.966 | 0.914 | 0.948 |

What would be worth trying next (not done, to keep heldout2 untouched): treat any explicit
year as a hard filter, and use the model only for the case it got right (years inside a
described commitment or period) and for company resolution.

Raw per-question results: `*/hybrid_*.questions.jsonl` in this folder.
