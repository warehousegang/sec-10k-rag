# sec-10k-rag

Retrieval-augmented generation over SEC 10-K filings, built to be measured.

The corpus is 150 annual reports (the three most recent 10-Ks of 50 large US companies across
tech, finance, healthcare, energy, industrials and consumer), about 18,000 pages of inline-XBRL
HTML with roughly 16,800 tables. Every retrieval change is scored against a fixed golden
question set before it is called an improvement.

> **Status: milestone 2 of 5** (ingestion and evaluation harness; hybrid retrieval, filters
> and reranking, each measured). Grounded answers with citations, the demo UI and deployment
> come next; see [Roadmap](#roadmap).

## Results

All numbers are on the 61 answerable golden questions, scored at the evidence level (see
[Evaluation](#evaluation)). With this many questions, differences under about 0.10 recall@10
are within noise; 95% intervals below are paired bootstrap over questions.

### Retrieval pipeline (structured chunks)

<!-- results:retrieval -->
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
| dense + filters + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
| hybrid + filters + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
| hybrid + filters + decompose + rerank:minilm [structured] | 0.500 | 1.000 | 0.643 | 0.800 |
<!-- /results:retrieval-by-type -->

What each stage bought, measured against the one before it:

| Step | recall@10 | MRR | Verdict |
|---|---|---|---|
| Baseline: dense | 0.549 | 0.311 | |
| + ticker/year filters from the question | +0.164 [+0.07, +0.26] | +0.106 [+0.06, +0.15] | **Biggest win.** Right-filing share of the top 10 goes from 0.53 to 0.99. |
| + BM25 hybrid (RRF) | −0.008 [−0.12, +0.12] | −0.012 | **No measurable gain.** Helps comparisons (0.50 → 0.71), costs numeric (0.75 → 0.70), raises recall@20. |
| + cross-encoder rerank (top 30) | +0.066 [−0.03, +0.16] | +0.128 [+0.02, +0.23] | **Better ordering**: hit@1 0.26 → 0.39. Costs ~1.5 s per query on CPU. |
| + per-filing decomposition | −0.016 [−0.04, 0.00] | +0.013 | **No gain**: once filters put both filings in the candidate pool, the misses are passage-level. |
| **All kept stages vs baseline** | **+0.221 [+0.12, +0.33]** | **+0.222 [+0.12, +0.33]** | Default pipeline: `hybrid+filters+rerank`. |

### Chunking: what actually helps

<!-- results:chunking -->
| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [fixed] | 0.287 | 0.385 | 0.533 | 0.197 | 0.227 | 0.098 | 0.867 | 0.343 | 24 |
| dense [structured_nohdr] | 0.303 | 0.361 | 0.426 | 0.209 | 0.237 | 0.131 | 0.787 | 0.325 | 8 |
| dense [structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 7 |
| dense + filters [fixed] | 0.467 | 0.574 | 0.697 | 0.339 | 0.376 | 0.213 | 1.000 | 0.993 | 12 |
| dense + filters [structured_nohdr] | 0.410 | 0.533 | 0.623 | 0.314 | 0.357 | 0.197 | 1.000 | 0.992 | 9 |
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

After the pipeline was frozen, 30 more questions were written (`eval/heldout.yaml`) from
filings and sections the golden set doesn't use, mostly 2023 and 2024 reports, and scored
without changing anything:

<!-- results:heldout -->
| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense [structured] | 0.667 | 0.717 | 0.783 | 0.413 | 0.465 | 0.267 | 1.000 | 0.537 | 10 |
| dense + filters [structured] | 0.633 | 0.700 | 0.850 | 0.473 | 0.503 | 0.333 | 1.000 | 0.877 | 8 |
| hybrid + filters [structured] | 0.600 | 0.700 | 0.800 | 0.466 | 0.510 | 0.300 | 1.000 | 0.873 | 10 |
| hybrid + filters + rerank:minilm [structured] | 0.583 | 0.750 | 0.900 | 0.500 | 0.545 | 0.367 | 1.000 | 0.873 | 1529 |
<!-- /results:heldout -->

**The filter gain did not hold up.** On these questions recall@10 is flat with filters
(−0.017, CI −0.13 to +0.10) and the full pipeline is +0.033 recall@10 and +0.087 MRR, both
with intervals spanning zero. The rules caused two misses that the unfiltered baseline got:

* "Starbucks ... in **FY25**": the year parser only reads four-digit years, so the question
  fell back to the latest report (FY2026) and excluded the right one.
* "What gas capacity is Chevron targeting with ... Tamar?": no year, so only the latest
  report was searched, but the fact appears only in the 2024 report.

Both are fixable (two-digit fiscal years; treat "latest" as a preference that boosts the
newest filing instead of a hard filter). Making those fixes turns this set into a
development set, so a fresh held-out set has to be written after them. Two lessons stand
regardless: hard filters from rules are brittle in exactly the cases a dev set doesn't
contain, and the 0.16 recall gain on the golden set was partly the golden set's own
phrasing.

### What's left

18 questions still miss some evidence in the top 10 (10 miss all of it), and every one of
them has the right filing at rank 1 but the wrong passage. Most are paraphrase gaps: "workforce" or "headcount" in the question
against "employed approximately 223,000 people" in the filing, or a comparison question
whose wording fits neither company's passage. A real query rewriter (one sub-question per
company or year, phrased the way a filing would say it) is the next thing to try. That needs
an LLM call, which arrives with milestone 3.

The filters are rules: an alias table for the 50 companies and a year parser. They were
checked against this golden set, and one rule was added after a miss (a bare "2025" for a
January year-end company reaches both annual reports that overlap 2025), so their score
here is optimistic, which the held-out check above confirms.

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

Unanswerable questions are not scored for retrieval; they exist to test abstention in
milestone 3.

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

## Running it

Requirements: Docker, or Python 3.12+ with [uv](https://docs.astral.sh/uv/) and Postgres 16
with pgvector.

```bash
cp .env.example .env          # set SEC_USER_AGENT to "app-name your@email"
make up                       # Postgres + API in Docker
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

Indexing all 112,801 chunks (both strategies) took about 70 minutes on 4 CPU cores.

## Known limitations

* Item labels are missing for GE Aerospace and Intel (see above).
* Tables are rendered as Markdown rows; multi-level column headers are flattened, so a number
  is retrievable but its column can be ambiguous without the header row.
* Reranking adds ~1.5 s per query on 4 vCPUs (MiniLM-L6 cross-encoder over 30 passages).
  A GPU, a smaller candidate pool or a distilled reranker would cut that.
* The golden set was written by one person against filings they had read, so it can lean
  toward facts stated in a single sentence. Multi-hop and comparison questions are the
  counterweight, and it will grow.

## Roadmap

1. ~~Ingestion, naive baseline, evaluation harness~~
2. ~~Hybrid search, metadata filters, reranking and decomposition, each measured against the
   baseline~~
   (Next: LLM query rewriting for paraphrase gaps, and a held-out question set.)
3. Answers from Claude with inline citations to exact passages, and abstention when
   retrieval is weak; faithfulness and citation accuracy metrics
4. Demo UI showing the retrieval trace beside each answer
5. Deployment with streaming, caching, rate limits and a spend cap; write-up
