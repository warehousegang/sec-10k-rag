# LLM-decided scope: plan, fixed before any LLM run

Written 2026-12-12, before the first call to the model. The prompt in
`src/tenk/retrieval/llm_scope.py` was written from the dev-set failure modes only; it will
not be edited in response to eval/heldout2.yaml.

Variants (all on structured chunks, hybrid + MiniLM rerank unless noted):

| name | scope |
|---|---|
| dense | none (baseline) |
| hybrid+filters+rerank | rules: companies + years from the question, years are a hard filter (current default) |
| hybrid+softfilters+rerank | rules, but years only *prefer* their filings (control: separates "soft" from "LLM") |
| hybrid+llmscope+rerank | Haiku decides companies, fiscal years and certainty; only "certain" years filter hard |

Sets: golden (dev, 61 answerable), heldout (dev, 30), heldout2 (true held-out, 29).

Primary comparison: llmscope vs the current default on heldout2, recall@10 and MRR, paired
bootstrap 95% intervals (10,000 resamples, seed 0). Decision rule: make LLM scope the
default only if its mean recall@10 is not lower than the current default on heldout2
**and** on the pooled dev sets. With n=29, an interval that spans 0 is reported as
"no measurable difference", not as a win.

Note: the soft-filters control was scored on all three sets while checking the rebuilt
index, before this plan was written (recall@10: golden 0.730, heldout 0.767, heldout2
0.879; current default: 0.746, 0.817, 0.897). It involves no model and nothing was
changed in response.
