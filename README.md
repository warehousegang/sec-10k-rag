# sec-10k-rag

Retrieval-augmented generation over SEC 10-K filings, built to be measured.

The corpus is 150 annual reports (the three most recent 10-Ks of 50 large US companies across
tech, finance, healthcare, energy, industrials and consumer), about 18,000 pages of inline-XBRL
HTML with roughly 16,800 tables. Every retrieval change is scored against a fixed golden
question set before it is called an improvement.

**Live demo: <!-- demo-url -->[sec-10k-rag-production.up.railway.app](https://sec-10k-rag-production.up.railway.app)<!-- /demo-url -->** · [How it was built](docs/blog-post.md)

![The demo: a cited answer beside its retrieval trace](docs/demo-trace.png)

### In one minute

* **Retrieval**: scope filters from the question, BM25 + dense fused with RRF, and a
  cross-encoder rerank lift recall@10 from **0.549 to 0.746** on the 61-question golden set
  (+0.197, 95% CI [+0.09, +0.31]).
* **Honest generalisation check**: on a held-out set written after the pipeline was frozen,
  the gain is **+0.034** (CI spans zero). Most of the golden-set gain came from rule-based
  scope filters that were tuned on it. The reranker is the one stage that helped everywhere.
* **Things that didn't work, measured and left out**: BM25 hybrid (−0.008), per-filing query
  decomposition (−0.016), and letting Claude Haiku decide the query's scope (worse MRR on
  every set, under a decision rule written down before the first call).
* **Answers**: Claude Sonnet answers from the top 8 passages with citations to exact quotes.
  It **declined all 32 unanswerable questions**, and **99–100% of claims** are supported by
  the retrieved passages. It also declines 15% of answerable dev questions, almost always
  because retrieval missed the evidence.
* **Production**: one Docker image on Railway, prebuilt index restored on first boot,
  per-visitor rate limits, a $2/day API budget enforced in the app, a hard host spend limit,
  and a JSON log line per question with latency per stage and cost. About $0.012 per new
  answer; cached answers cost nothing.

![Recall@10 by pipeline stage, and baseline vs full pipeline on each question set](docs/recall.png)

## Architecture

```mermaid
flowchart LR
  subgraph offline["Offline: tenk download / tenk index"]
    E[SEC EDGAR] --> P["parse<br/>items, pages, tables"] --> C["chunk<br/>structure-aware + context header"]
    C --> EMB["embed<br/>arctic-embed-xs, ONNX on CPU"]
  end
  EMB --> PG[("Postgres + pgvector<br/>HNSW per chunker")]
  C --> BM[("BM25 index<br/>bm25s")]

  subgraph query["Per question: /api/ask"]
    Q[question] --> S["scope<br/>companies + fiscal years"]
    S --> D[dense] & B[BM25]
    D & B --> F[RRF fusion] --> R["cross-encoder rerank<br/>MiniLM, top 30"]
    R --> G{"score gate"}
    G -->|top 8 passages| LLM["Claude Sonnet<br/>cited answer, may decline"]
  end
  PG --> D
  BM --> B
  LLM --> UI["React UI<br/>answer + retrieval trace"]

  subgraph guard["Guards"]
    RL[rate limit per visitor] --- BUD["daily $ budget"] --- CACHE["response cache<br/>(SQLite)"]
  end
  guard -.-> LLM
```

The evaluation harness (`tenk eval`, `tenk answer-eval`) runs the same pipeline objects as
the server, so every number in this README is the code path the demo uses.

## Results

All numbers are on the 61 answerable golden questions, scored at the evidence level (see
[Evaluation](#evaluation)). With this many questions, differences under about 0.10 recall@10
are within noise; 95% intervals below are paired bootstrap over questions.

### Retrieval pipeline (structured chunks)

<!-- results:retrieval -->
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
<!-- /results:retrieval -->

Recall@10 by question type:

<!-- results:retrieval-by-type -->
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
<!-- /results:retrieval-by-type -->

What each stage bought on the golden set, measured against the one before it:

| Step | recall@10 | MRR | Verdict |
|---|---|---|---|
| Baseline: dense | 0.549 | 0.311 | |
| + ticker/year scope from the question | +0.164 [+0.07, +0.26] | +0.106 [+0.06, +0.15] | Large here, but **did not hold up on held-out questions** (below). |
| + BM25 hybrid (RRF) | −0.008 [−0.12, +0.11] | −0.008 | **No measurable gain.** Raises recall@20; helps comparisons, costs numeric questions. |
| + cross-encoder rerank (top 30) | +0.041 [−0.07, +0.15] | +0.100 [−0.01, +0.21] | **Better ordering**: hit@1 0.26 → 0.36. The one stage that helped on every question set. Costs ~1.5 s per query on CPU. |
| + per-filing decomposition | −0.016 [−0.04, 0.00] | +0.011 | **No gain**: once both filings are in the candidate pool, the misses are passage-level. |
| **All kept stages vs baseline** | **+0.197 [+0.09, +0.31]** | **+0.198 [+0.09, +0.30]** | Default pipeline: `hybrid+filters+rerank`. |

### Chunking: what actually helps

<!-- results:chunking -->
| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [fixed] | 0.287 | 0.385 | 0.533 | 0.197 | 0.227 | 0.098 | 0.867 | 0.343 | 66 |
| dense [structured_nohdr] | 0.303 | 0.361 | 0.426 | 0.209 | 0.237 | 0.131 | 0.787 | 0.325 | 97 |
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 8 |
| dense + filters [fixed] | 0.467 | 0.574 | 0.697 | 0.339 | 0.376 | 0.213 | 1.000 | 0.993 | 16 |
| dense + filters [structured_nohdr] | 0.410 | 0.533 | 0.607 | 0.313 | 0.357 | 0.197 | 1.000 | 0.992 | 20 |
| dense + filters [structured] | 0.516 | 0.713 | 0.828 | 0.417 | 0.474 | 0.295 | 1.000 | 0.992 | 9 |
<!-- /results:chunking -->

<!-- results:chunking-by-type -->
| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense [fixed] | 0.286 | 0.714 | 0.357 | 0.350 |
| dense [structured_nohdr] | 0.071 | 0.571 | 0.500 | 0.350 |
| dense [structured] | 0.214 | 0.857 | 0.429 | 0.575 |
| dense + filters [fixed] | 0.571 | 0.714 | 0.429 | 0.575 |
| dense + filters [structured_nohdr] | 0.214 | 0.857 | 0.571 | 0.525 |
| dense + filters [structured] | 0.500 | 1.000 | 0.429 | 0.750 |
<!-- /results:chunking-by-type -->

`structured_nohdr` uses the structured chunker's boundaries but embeds the passage alone.
It separates the two things milestone 1's comparison mixed together:

* **The context header is the whole gain.** Adding the one-line header (company, fiscal
  year, Item, sub-heading) to what is embedded is worth +0.189 recall@10 [+0.09, +0.30].
  It still helps with filters on (+0.18), so it is not just identifying the company: the
  Item and sub-heading tell the embedding what a passage is about, which a table full of
  numbers can't.
* **Respecting section and paragraph boundaries alone did nothing** (−0.025 vs fixed
  windows, CI spans zero). The careful splitting matters for citations and for showing
  readable passages, not for retrieval.

### Held-out check

The golden set was used to develop the pipeline, so two held-out sets were written after
it was frozen, from filings and sections the golden set doesn't use (mostly 2023 and 2024
reports), and committed before being scored:

| Question set | n | Baseline recall@10 | Full pipeline recall@10 | Δ recall@10 | Δ MRR | Scope filters alone, Δ recall@10 |
|---|---:|---:|---:|---|---|---|
| golden (development) | 61 | 0.549 | 0.746 | +0.197 [+0.09, +0.31] | +0.198 [+0.09, +0.30] | +0.164 [+0.07, +0.26] |
| held-out 1 (now development, see below) | 30 | 0.717 | 0.817 | +0.100 [−0.07, +0.27] | +0.132 [−0.02, +0.28] | +0.017 [−0.08, +0.12] |
| held-out 2 | 29 | 0.862 | 0.897 | +0.034 [−0.10, +0.17] | +0.018 [−0.12, +0.16] | −0.069 [−0.21, +0.07] |

What this says:

* **The scope filters are where the golden-set gain came from, and they don't generalise.**
  The first held-out set exposed two flaws: "FY25" wasn't parsed, and a question with no
  year was hard-filtered to the latest report even when the fact was only in an older one.
  Both are fixed (two-digit fiscal years; with no year, all of the company's reports are
  searched and the latest is preferred through extra fused rankings rather than a filter).
  That made held-out 1 a development set, so held-out 2 was written next. On it, scope
  filtering still costs three questions: a year in the question that describes the fact
  rather than the report ("committed to deliver gas from 2024 through 2026", found in the
  2023 report), and two questions with no year whose labelled evidence is in an older
  report while the latest report states a newer figure. The last two are arguably label
  problems (an undated question should be answered from the latest report), but that is the
  point: rule-based scoping makes confident decisions the question doesn't support.
* **The questions are easier than the golden set.** Held-out questions are mostly single
  MD&A sentences with distinctive terms, so the baseline already finds 86% of the evidence
  on held-out 2. The golden set has more table lookups, comparisons and multi-hop questions.
* **Reranking is the stage that held up.** It improved recall@10 and MRR on all three sets,
  though on the held-out sets alone the intervals include zero.
* Net: the pipeline is at least as good as the baseline everywhere, with a large, real gain
  on the harder golden questions, but this evaluation does not support claiming that the
  scope rules generalise. Letting an LLM decide scope is measured next.

### Does an LLM decide scope better than the rules?

The plan, variants and decision rule were committed before the first model call
([PLAN.md](eval/results/scope/PLAN.md)); full results in
[RESULTS.md](eval/results/scope/RESULTS.md). Haiku reads the question and returns the
companies, the fiscal years and how certain it is that the question pins the report; only a
certain year becomes a hard filter. A no-LLM control softens every year the same way.

| Set | n | Rules (default) | Soft-year control | Haiku scope | Haiku − rules, recall@10 | Haiku − rules, MRR |
|---|---:|---:|---:|---:|---|---|
| held-out 2 | 29 | 0.897 | 0.879 | 0.914 | +0.017 [−0.05, +0.10] | −0.079 [−0.16, −0.01] |
| golden (dev) | 61 | 0.746 | 0.730 | 0.746 | +0.000 [+0.00, +0.00] | −0.036 [−0.07, −0.01] |
| held-out 1 (dev) | 30 | 0.817 | 0.767 | 0.717 | −0.100 [−0.20, −0.02] | −0.163 [−0.26, −0.08] |

**Rules stay the default.** Haiku scope fixed the one held-out miss the plan targeted (a
year that describes a commitment, not the report) but treats "in 2024" as uncertain, since
the next report also discusses 2024; the neighbouring reports then crowd out the evidence.
MRR drops on every set, and the soft control shows most of that cost comes from soft year
filtering rather than from the model. It cost about $0.0001 and 800 ms per query.

### Cited answers and abstention

The default pipeline's top 8 passages go to Claude Sonnet as document blocks, so each
citation carries the exact text it points to and links to that sentence on sec.gov. The
system declines ("I don't know") when the top rerank score is very low or when the model
finds the passages don't answer the question. Grading: Claude Haiku for correctness and
per-claim support; citation precision is deterministic (the gold quote must be in the cited
passage). Full results and caveats: [RESULTS.md](eval/results/answers/RESULTS.md).

| Metric | golden (dev) | held-out 1 (dev) | held-out 2 | unanswerable 2 (held-out) |
|---|---:|---:|---:|---:|
| answerable / unanswerable | 61 / 12 | 30 / 0 | 29 / 0 | 0 / 20 |
| correct | 0.721 | 0.700 | 0.931 | |
| correct when it answered | 0.846 | 0.840 | 0.964 | |
| declined an answerable question | 0.148 | 0.167 | 0.034 | |
| declined an unanswerable question | 1.000 | | | 1.000 |
| faithfulness (claims supported by the passages) | 1.000 | 0.992 | 0.986 | |
| citation support (claim supported by its own citation) | 0.857 | 0.828 | 0.809 | |
| citation precision (cited passage holds gold evidence) | 0.638 | 0.631 | 0.720 | |
| cost per answer | $0.012 | $0.013 | $0.012 | $0.010 |

* **It declined all 32 unanswerable questions** and almost every claim is grounded in a
  retrieved passage. The model did nearly all of that: the score gate caught 1 of 32.
* **Wrong declines are a retrieval problem.** In 10 of 15, the evidence wasn't in the 8
  passages; in the other 5 (mostly comparisons) only half of it was. Six are headcount
  questions, the paraphrase gap below. Better recall would turn these into answers.
* **Citation precision is a lower bound**: correct supporting context without the gold
  quote (a prior-year table, say) counts against it.
* The whole run, 152 questions answered and graded, cost $1.92.

**Declines explain themselves.** A bare "I don't know" reads like an error, so every decline
now carries a short note: one sentence on why (a false premise, a metric the 10-K doesn't
disclose, a company or year not covered), plus the closest cited fact when there is one, and
2–3 example questions about the same companies. Claude Haiku writes the note from the same 8
passages (~$0.001 each); when the score gate fired, the note is rule-based and free. The
answer call itself is unchanged, so the decline numbers above still hold. `tenk decline-eval`
regenerates a note for all 47 declines in the eval runs and has Haiku grade them:

| decline notes (47 declines: 32 unanswerable, 15 false declines) | result |
|---|---|
| still declined after re-answering | 47/47 |
| note grounded in the passages it saw (LLM notes) | 45/45 |
| note doesn't sneak in an answer | 43/45 |
| cost for all 47 | $0.06 |

The two "answers" are both false declines where the evidence was there: for Costco's
warehouses outside the U.S. the note subtracts 647 U.S. from 939 total and gets 292, which is
right. Results in `eval/results/answers/declines/`.

### What's left

On the golden set, the questions that still miss evidence in the top 10 almost all have the
right filing at rank 1 but the wrong passage. Most are paraphrase gaps: "workforce" or
"headcount" in the question against "employed approximately 223,000 people" in the filing,
or a comparison question whose wording fits neither company's passage. A query rewriter
(one sub-question per company or year, phrased the way a filing would say it) is the next
thing to try; see [What I'd do next](#what-id-do-next).

The filters are rules: an alias table for the 50 companies and a year parser. They were
checked against this golden set, and one rule was added after a miss (a bare "2025" for a
January year-end company reaches both annual reports that overlap 2025), so their score
here is optimistic; the held-out check above measures by how much.

## Demo UI

`make up` (or `make web` then `uv run tenk bootstrap && uv run uvicorn tenk.api.main:app`) serves the demo at
<http://localhost:8000>. A question gets a streamed answer on the left and, on the right, the
trace that produced it:

* **Stages**: scope, dense and BM25 retrieval with RRF fusion, cross-encoder rerank, the
  abstention gate and generation, each with its wall time, or struck through when the
  selected variant leaves it out.
* **Scope**: the companies and years read from the question and the filings searched.
* **Candidates**: the 30 passages after fusion and rerank, with each passage's dense rank,
  BM25 rank, RRF score, rerank score and how far the reranker moved it. A dashed line marks
  the 8 that go to Claude; the passages it cited are highlighted with their citation numbers.
  Click a row to read the passage with the cited sentences marked.
* **Citations**: hovering a marker in the answer shows the quote and highlights its passage
  in the trace; each source links to the filing on sec.gov, scrolled to the quote.
* **Compare**: runs the same question through two pipeline variants side by side (full
  pipeline vs. the dense baseline by default), so the effect of scope filters and reranking
  is visible on any question.

**Example questions**: 116 questions from the evaluation sets, grouped by kind (look up a
fact, compare companies, change over time, should decline), with Shuffle and Surprise me.
`tenk examples` picks them: graded correct and fully faithful (or correctly declined), then
replayed through the live pipeline with the LLM cache only, so every one is answered for
free. The start page also lists the 50 companies and the fiscal years indexed.

`/?q=...&v=...&compare=1&v2=...` links to a question and variant pair; `&embed=1` drops the
page header for embedding in an iframe.

![Full pipeline and dense baseline side by side](docs/demo-compare.png)

| Endpoint | Returns |
|---|---|
| `GET /api/ask?q=&variant=` | Server-sent events: `retrieval` (scope, timings, ranked candidates with per-stage scores), `delta` (answer text), `segment` (a finished span with its citations), `done` (citations, abstention, cost, latency) or `error`. |
| `GET /api/answer?q=&variant=` | The same answer as one JSON object. |
| `GET /api/search?q=&variant=&k=` | Retrieval only, with the trace. |
| `GET /api/config` | Variants offered in the UI, example questions, the companies and years indexed. |
| `GET /api/stats` | Today's API spend against the budget, questions served, share from cache, p50/p95 latency of uncached answers. |

Streaming uses the same request body as the evaluation, so the response cache serves both:
an evaluated question replays from `data/llm_cache.sqlite` at reading pace and costs
nothing, and the UI says when an answer came from the cache. Retrieval results are kept in
an in-process LRU, which skips the 1.5 s rerank on repeat questions. Each answered question
logs one JSON line (`tenk.queries`) with the variant, per-stage latency, LLM cost and
whether it was cached.

The frontend is React + TypeScript built with Vite (`web/`), about 75 kB gzipped plus fonts,
and FastAPI serves the built files, so the demo is one container with one origin. Next.js
would add a Node server to deploy for a single page with no server rendering needs.

## Deployment and running costs

The demo is one container (FastAPI serving the API and the built UI) plus Postgres with
pgvector, on [Railway](https://railway.com). Railway was chosen because it builds from this
repo's Dockerfile on every push to `main`, offers a pgvector Postgres, and has a **hard
usage limit** that takes the services offline rather than billing past it. A fixed-price
VPS would be cheaper but means running a server; serverless (scale to zero) would mean a
cold start that loads two ONNX models and a 20 MB BM25 index on the first visit.

| | |
|---|---|
| Image | ~430 MB compressed; the embedding and reranker models are baked in, so a container starts without downloads. |
| Memory | ~1.1 GB for the API with both models loaded, ~170 MB for Postgres. |
| First boot | `tenk bootstrap` sees an empty database and restores the [prebuilt index](https://github.com/warehousegang/sec-10k-rag/releases) (150 filings, 66,654 chunks): binary `COPY` files checked against SHA-256 sums, then HNSW and GIN indexes built. Under a minute, then a no-op on later boots. |
| Hosting cost | Roughly $15–20 a month at Railway's usage prices, capped by a $25 hard limit. |
| API cost | ~$0.012 per new answer (Sonnet), $0 for cached ones. |

To run your own copy, follow [docs/deploy.md](docs/deploy.md) (about 15 minutes in web
dashboards).

**Limits on the public demo** (all environment variables, see `.env.example`):

| Guard | Default | Why |
|---|---|---|
| Daily API budget | $2.00 (`DAILY_BUDGET_USD`) | Spend per UTC day is kept in SQLite on a volume and checked before every paid call. Once it's spent, new questions are declined politely and cached ones (including every example) still work. A separate Anthropic workspace with its own monthly limit is the backstop behind it. |
| Per-visitor rate limit | 5/minute, 40/day | Sliding windows keyed on the client address from Railway's `X-Real-IP`. These are for fairness: the budget is the hard cap even if an address is spoofed. |
| Retrievals in flight | 2, others queue up to 20 s | Embedding and reranking are CPU-bound, so at most two run at once and the rest wait their turn (then get "busy, try again"). Cached retrievals and answer streaming take no slot, and the ONNX thread count follows the container's CPU quota rather than the host's core count. |
| Response cache | all Claude calls | Keyed by a hash of the full request body, so a repeated question (or an evaluated one) replays at reading pace for free. Retrieval results are cached in memory. |

Every answered question logs one JSON line, for example:

```json
{"q": "Which had the larger order backlog at the end of 2025, Boeing or Caterpillar?",
 "variant": "hybrid+filters+rerank", "abstained": false, "abstain_reason": null,
 "cost_usd": 0.0, "llm_cached": true, "llm_calls": 1,
 "timings_ms": {"scope": 0.3, "retrieve": 236.4, "rerank": 1628.7, "generate": 1247.8},
 "latency_ms": 3315}
```

(`generate` is the cached answer replayed at reading pace; a fresh Sonnet answer takes a few
seconds and costs about a cent.)

## How it works

```
EDGAR ─► download ─► parse ─► chunk ─► embed ─► Postgres + pgvector ┐
         (cached,    (items,   (fixed | (local    (HNSW per chunker)  ├─► fuse (RRF) ─► rerank ─► eval
          rate-       pages,   struct-   ONNX)    BM25 index (bm25s) ─┘    ▲
          limited)    tables)  ured)                                       │
question ─► scope: companies + fiscal years named ─► filter to those filings ┘
```

| Stage | Module | What it does |
|---|---|---|
| Download | `tenk.ingest.edgar` | Polite EDGAR client: declared User-Agent, rate limit, retries, on-disk cache. |
| Parse | `tenk.ingest.parse` | Inline-XBRL HTML to ordered text and table blocks with page, 10-K Item and sub-heading. |
| Chunk | `tenk.ingest.chunk` | Two strategies, so their effect can be measured (below). |
| Index | `tenk.ingest.pipeline` | Incremental: a filing is re-chunked only when its bytes, the parser, the chunker or the model change. |
| Scope | `tenk.retrieval.query` | Companies and years named in the question, mapped to the filings to search. |
| Retrieve | `tenk.retrieval.dense`, `.sparse` | Dense (pgvector, exact scan when filtered) and BM25 (bm25s). |
| Fuse, rerank | `tenk.retrieval.pipeline` | RRF fusion, cross-encoder rerank, optional per-filing decomposition; every stage switchable for ablations, per-stage scores kept for the trace. |
| Evaluate | `tenk.eval` | Evidence-level recall@k, MRR and nDCG over the golden set, overall and by question type. |

### Chunking strategies

* **fixed**: the naive baseline. Flatten the filing and cut 300-word windows with 50 words of
  overlap. Windows freely straddle sections and split tables mid-row.
* **structured**: never crosses an Item boundary, packs whole paragraphs up to 300 words,
  makes each table its own chunk (split by rows with the header repeated), and embeds a short
  context header (company, fiscal year, Item, sub-heading) with each chunk without showing it
  as passage text.

## What the real filings taught the ingestion code

The first version was written against a tidy fixture. Running it on 150 real filings found
these problems, each now handled and covered by a test:

| Problem in the data | Effect before the fix | Fix |
|---|---|---|
| EDGAR's submissions index holds only the latest ~1,000 filings. Banks file thousands of prospectus supplements a year. | JPM, BAC, GS, MS and WFC got 1 of 3 10-Ks. | Follow the paginated `files` listing until enough 10-Ks are found. |
| Exxon Mobil's 2026 holding-company reorganization moved the XOM ticker to a new CIK with no 10-Ks. | XOM silently missing. | Optional `cik` override column in `companies.csv`. |
| IBM and Wells Fargo put MD&A and the financial statements in Exhibit 13 and incorporate it by reference. | WFC's 2025 10-K parsed to 88K characters of cover pages and cross-references. | Read the filing index, download Exhibit 13, parse it as pseudo-item `EX-13`. |
| Fiscal-year labels differ for January year-ends: Home Depot calls the year ending Feb 2026 "fiscal 2025", NVIDIA calls the year ending Jan 2026 "fiscal 2026". The XBRL cover tag says which, but Salesforce tagged two different years "2025". | Questions about "fiscal 2025" hit the wrong filing. | Per-company offset taken from the majority of its XBRL tags, so one bad tag can't shift it. |
| Many filings mark each page break twice (an `<hr>` plus a CSS page break). | Page numbers in citations were doubled. | A break only counts once something has been printed on the page. |
| Running headers ("TABLE OF CONTENTS RISK FACTORS") and numbered footers ("2025 FORM 10-K 23", "MD&A 18"). | Noise in every chunk; the header was mistaken for the section heading. | Drop first/last-on-page lines that repeat across 5+ pages (keeping the first occurrence of a repeated header). |
| Morgan Stanley, McDonald's and Honeywell drop the "Item 1A." labels and use bare titles, sometimes in a non-standard order. | Whole filings filed under "front matter". | Fall back to matching canonical section titles when fewer than two labelled Items are found. |

Still unmapped: GE Aerospace and Intel organise their 10-Ks around their own headings and a
cross-reference index at the back, so their blocks keep the `front` item. Retrieval doesn't
depend on Item labels; the context headers and Item filters do.

## Evaluation

`eval/golden.yaml` holds 73 questions written against the filings:

| Type | n | Example |
|---|---:|---|
| numeric | 40 | How much did UPS's average daily package volume change in 2025? |
| factual | 7 | Which Honeywell business was spun off in 2025, and under what name? |
| multi_hop | 7 | How did Tesla's vehicle deliveries change between 2024 and 2025? (two filings) |
| comparison | 7 | Which had the larger order backlog at the end of 2025, Boeing or Caterpillar? |
| unanswerable | 12 | How many Cybertrucks did Tesla deliver in 2025? (not disclosed) |

Relevance is defined by **evidence, not chunk ids**. Each answerable question lists one or
more `(ticker, fiscal_year, verbatim quote)` items. A retrieved chunk supports an evidence
item when it comes from that filing and contains at least 60% of the quote's word trigrams
(tolerating a quote split by a chunk boundary or re-flowed by table parsing). Because no
label refers to a chunk, the same golden set scores any chunking strategy fairly, which is
what makes chunking ablations possible. `tenk check-golden` verifies every quote is present
in its filing.

Metrics, all at the evidence level:

* **recall@k**: share of a question's evidence items found in the top k. For a multi-hop
  question, half the evidence is half an answer.
* **MRR**: reciprocal rank of the first supporting chunk.
* **nDCG@k**: binary gain counted only the first time each evidence item is covered, so ten
  copies of one fact don't look like a perfect ranking.
* **hit@1**: the top chunk supports some evidence item.

Unanswerable questions are not scored for retrieval; they test abstention (see
[Cited answers and abstention](#cited-answers-and-abstention)).

## Design decisions

* **Postgres + pgvector, not a dedicated vector DB.** One database holds documents,
  chunks and vectors. pgvector 0.6's HNSW index filters after the approximate search, so a
  filtered query (a few hundred chunks of one filing) runs as an exact scan instead, which
  is both correct and fast at this size.
* **Real BM25, not Postgres `ts_rank`.** `ts_rank` has no inverse document frequency, which
  matters when "revenue" is on every page and "Keytruda" on a handful. The sparse side is
  Okapi BM25 (bm25s, stemmed), built from the chunks table and cached on disk.
* **Rules before an LLM for query scope.** The corpus is a closed set of 50 companies, so an
  alias table and a year parser are deterministic, free and easy to test. An LLM rewriter
  can replace them later and be measured against them. Chunks are
  list-partitioned by chunker, so each strategy has its own HNSW index and queries never
  post-filter the other strategies' vectors.
* **Local CPU embeddings.** `snowflake-arctic-embed-xs` via fastembed (ONNX): no API key, no
  per-query cost, and fast enough for a small always-on server. It was chosen over
  `bge-small-en-v1.5` after measuring 2.2x higher indexing throughput on 10-K chunks
  (29 vs 13 chunks/s on 4 vCPUs) for near-equal published retrieval quality. Swapping models
  is a config change; the index state hash forces a re-embed.
* **Evidence quotes instead of chunk labels**, for the reason above.
* **Incremental indexing.** `index_state.config_hash` covers the filing bytes, parser version,
  chunker and embedding model, so re-running `tenk index` only touches what changed.
* **Snapshot as binary `COPY` files, not `pg_dump`.** The deploy target runs Postgres 18 and
  development runs 16; `pg_restore` ties the client to the server version and needs extra
  binaries in the image. Binary `COPY` through psycopg is version-independent, needs nothing
  in the image, and lets the restore load rows first and build HNSW afterwards, which is far
  faster than inserting into an indexed table.
* **Spend control in three layers.** Railway's hard usage limit caps hosting, a dedicated
  Anthropic workspace with a monthly limit caps the API key, and the app's daily budget keeps
  one bad day from using the month. Only the last can degrade gracefully (cached answers keep
  working), so it is the one visitors should ever hit.
* **One container, one origin.** FastAPI serves the built React app, so there is no CORS, no
  second service, and the UI can be embedded on another site with an iframe (`?embed=1`).

## Running it

Requirements: Docker, or Python 3.12+ with [uv](https://docs.astral.sh/uv/) and Postgres 16+
with pgvector.

**One command**, using the prebuilt index (no 70-minute ingest):

```bash
cp .env.example .env          # add TENK_ANTHROPIC_API_KEY (examples work without it)
make up                       # Postgres + API; first start restores the index (~1 min)
open http://localhost:8000
```

**From scratch**, re-downloading and indexing the filings:

```bash
cp .env.example .env          # also set SEC_USER_AGENT to "app-name your@email"
make up
make corpus                   # download 150 10-Ks (~500 MB) and index both chunkers
make eval                     # score retrievers; writes eval/results/
```

Locally without Docker: `uv sync`, then `uv run tenk download`, `uv run tenk index`,
`uv run tenk eval`. `uv run tenk search "question"` prints the default pipeline's top hits
with per-stage scores; `--variant dense` gives the baseline. The two results tables above
come from:

```bash
tenk eval --table retrieval --chunker structured --variant dense --variant bm25 \
  --variant hybrid --variant dense+filters --variant hybrid+filters \
  --variant hybrid+filters+decompose --variant hybrid+rerank --variant dense+filters+rerank \
  --variant hybrid+filters+rerank --variant hybrid+filters+decompose+rerank --readme README.md
tenk index --chunker structured_nohdr
tenk eval --table chunking --chunker fixed --chunker structured_nohdr --chunker structured \
  --variant dense --variant dense+filters --readme README.md
```

Answers need an Anthropic API key in `TENK_ANTHROPIC_API_KEY` (or `ANTHROPIC_API_KEY`).
Every Claude response is cached in `data/llm_cache.sqlite` by request hash, so re-running an
evaluation is free; `TENK_LLM_OFFLINE=1` replays the cache only. Cost per call is logged.

```bash
tenk ask "What was Apple's total net sales in fiscal 2024?"
tenk answer-eval --golden eval/golden.yaml --golden eval/heldout.yaml --name dev
tenk answer-eval --golden eval/heldout2.yaml --golden eval/unanswerable2.yaml --name heldout
tenk eval --golden eval/heldout2.yaml --chunker structured --out eval/results/scope/heldout2 \
  --variant dense --variant hybrid+filters+rerank --variant hybrid+softfilters+rerank \
  --variant hybrid+llmscope+rerank   # scope experiment, per set
```

Indexing all 112,801 chunks (both strategies) took about 70 minutes on 4 CPU cores.

## Known limitations

* Item labels are missing for GE Aerospace and Intel (see above).
* Tables are rendered as Markdown rows; multi-level column headers are flattened, so a number
  is retrievable but its column can be ambiguous without the header row.
* Reranking adds ~1.5 s per query on 4 vCPUs (MiniLM-L6 cross-encoder over 30 passages).
  A GPU, a smaller candidate pool or a distilled reranker would cut that.
* Citation links use sec.gov text fragments. A citation inside a table quotes the Markdown
  rendering (`| 2024 | 2023 |`), which isn't the page's text, so those links open the filing
  without highlighting the passage.
* Answers decline when retrieval misses half of a comparison instead of answering the half
  they have; 15% of answerable dev questions are declined.
* The golden set was written by one person against filings they had read, so it can lean
  toward facts stated in a single sentence. Multi-hop and comparison questions are the
  counterweight. At 61 + 30 + 29 answerable questions, differences under ~0.10 recall@10
  are noise, which is why most ablation verdicts here are "no measurable gain".
* The demo's rate limits live in process memory, which is right for one replica and wrong
  for several (they'd move to Redis). The daily budget is checked before a call and charged
  after, so two concurrent questions can overshoot it by a few cents.
* The corpus is a frozen snapshot of three fiscal years; nothing re-indexes when a company
  files a new 10-K. Incremental indexing exists (`tenk index` only touches changed filings),
  but there is no scheduled job running it.

## What I'd do next

In order of expected impact on answer quality, based on where the evaluation says the
errors are:

1. **Query rewriting for paraphrase gaps.** Most remaining retrieval misses have the right
   filing at rank 1 and the wrong passage ("headcount" vs "employed approximately 223,000
   people"). HyDE-style rewriting, phrased the way a filing would say it, measured on
   held-out 2 with the decision rule written first, as the scope experiment was.
2. **Answer the half you have.** Comparisons are declined when retrieval finds one company's
   evidence but not the other's. A per-company retrieval budget, or answering partially with
   an explicit gap, would convert many of the 15% false declines.
3. **Hard-filter explicit years only.** The scope experiment's failure was "in 2024" treated
   as uncertain. Rules for explicit years plus an LLM only for described periods ("the year
   the spin-off closed") was the obvious variant not yet tried.
4. **A bigger, less author-biased question set**, partly written by someone who hasn't read
   the filings, so that smaller effects (the reranker on held-out sets) can be resolved.
5. **Table-aware citations**: map a cited Markdown table row back to the filing's HTML so
   table citations highlight on sec.gov like text citations do.

## Milestones

1. ~~Ingestion, naive baseline, evaluation harness~~
2. ~~Hybrid search, metadata filters, reranking and decomposition, each measured against the
   baseline~~
3. ~~Answers from Claude with inline citations to exact passages, and abstention when
   retrieval is weak; faithfulness and citation accuracy metrics~~ (LLM-decided query scope
   measured and not adopted)
4. ~~Demo UI showing the retrieval trace beside each answer, with streaming and a
   side-by-side comparison of pipeline variants~~
5. ~~Deployment with rate limits and a spend cap; write-up~~
