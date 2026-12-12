# Cited answers: results

Run 2026-12-12. Retrieval is the default pipeline (hybrid + rule scope + MiniLM rerank,
structured chunks); the top 8 passages go to `claude-sonnet-5-5` as API document blocks, so
every citation carries the exact text it points to. Grading uses `claude-haiku-5-5`;
citation precision and evidence cited are deterministic (the gold evidence quote must be in
the cited passage). Abstention: a retrieval gate (top rerank score below −3.0) plus the
model's instruction to answer with a fixed "I don't know" sentence when the passages don't
support an answer.

`golden` and `heldout` are development sets (the gate threshold and prompt were set on
them); `heldout2` and `unanswerable2` were not looked at before this run.

| Metric | golden (dev) | heldout (dev) | heldout2 (held-out) | unanswerable2 (held-out) |
|---|---:|---:|---:|---:|
| answerable / unanswerable | 61 / 12 | 30 / 0 | 29 / 0 | 0 / 20 |
| correct (of answerable) | 0.721 | 0.700 | 0.931 | |
| correct or partially correct | 0.836 | 0.800 | 0.966 | |
| correct when it answered | 0.846 | 0.840 | 0.964 | |
| declined an answerable question | 0.148 | 0.167 | 0.034 | |
| declined an unanswerable question | 1.000 | | | 1.000 |
| faithfulness (claims supported by the passages) | 1.000 | 0.992 | 0.986 | |
| citation support (claim supported by its own citation) | 0.857 | 0.828 | 0.809 | |
| citation precision (cited passage holds gold evidence) | 0.638 | 0.631 | 0.720 | |
| gold evidence cited | 0.779 | 0.860 | 0.875 | |
| gold evidence in the 8 passages | 0.798 | 0.900 | 0.875 | |
| answer cost per question (Sonnet) | $0.0124 | $0.0131 | $0.0115 | $0.0097 |

Total spend for all 152 questions, answers and grading: $1.92 (Sonnet $1.84, Haiku $0.08).

## What it shows

* **It doesn't make things up.** Every one of the 32 unanswerable questions was declined,
  and 98.6–100% of claims are supported by the retrieved passages. Of 105 answers given,
  2 were graded incorrect, both on dev sets. One is a real error (UPS headcount from the
  previous year's report). The other is a label problem: asked for Goldman's 2024 provision
  for credit losses, the model gave the firmwide $1.35 billion with exact citations, while
  the reference holds a $40 million segment figure. The label is left as scored. None on
  heldout2.
* **Declining is where answerable questions are lost, and the cause is retrieval.** All 15
  wrong declines came from the model, not the score gate (the gate caught 1 of 32
  unanswerables; the model caught the rest). In 10 of the 15, the gold evidence was not in
  the 8 passages the model saw (first supporting chunk at rank 9 or lower, or not in the
  top 20); in the other 5, mostly comparisons, only one side's evidence was. Six are
  headcount questions, the paraphrase gap noted in the retrieval results. The model
  declines rather than half-answering a comparison.
* **Citation precision understates accuracy.** It counts any citation to a passage without
  the gold quote as wrong, including correct supporting context (a prior-year figure from
  another table). Citation support, judged per claim, is 0.81–0.86; the gap between that and
  faithfulness (≈0.99) is claims supported by some passage the model saw, but not by the
  one it cited.
* **Held-out 2 is easier than the golden set**, as it was for retrieval: mostly single MD&A
  sentences.

Per-question answers, citations and grades: `*/*.answers.jsonl` in this folder.
