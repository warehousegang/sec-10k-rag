# sec-10k-rag

Retrieval-augmented generation over SEC 10-K filings, built to be measured.

The corpus is 150 annual reports (the three most recent 10-Ks of 50 large US companies across
tech, finance, healthcare, energy, industrials and consumer), about 18,000 pages of inline-XBRL
HTML with roughly 16,800 tables. Every retrieval change is scored against a fixed golden
question set before it is called an improvement.

> **Status: milestone 1 of 5** (ingestion, naive baseline, evaluation harness). Hybrid search
> and reranking, grounded answers with citations, the demo UI and deployment come next; see
> [Roadmap](#roadmap).

## Baseline results

Dense retrieval only (top-k cosine over `snowflake-arctic-embed-xs` embeddings in pgvector, no
query rewriting, no keyword signal, no reranking), on the 61 answerable golden questions.
A chunk counts as relevant when it comes from the right filing and contains the evidence
quote (see [Evaluation](#evaluation)).

<!-- results:baseline -->
| Retriever | recall@5 | recall@10 | recall@20 | mrr | ndcg@10 | hit@1 | right company in top 10 | right filing in top 10 | p50 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense[fixed] | 0.287 | 0.385 | 0.533 | 0.197 | 0.227 | 0.098 | 0.867 | 0.343 | 9 |
| dense[structured] | 0.402 | 0.549 | 0.713 | 0.311 | 0.352 | 0.197 | 0.993 | 0.534 | 16 |
<!-- /results:baseline -->

Recall@10 by question type:

<!-- results:baseline-by-type -->
| recall@10 | comparison (n=7) | factual (n=7) | multi_hop (n=7) | numeric (n=40) |
|---|---:|---:|---:|---:|
| dense[fixed] | 0.286 | 0.714 | 0.357 | 0.350 |
| dense[structured] | 0.214 | 0.857 | 0.429 | 0.575 |
<!-- /results:baseline-by-type -->

<!-- results:notes -->
What the baseline shows (n = 61 answerable questions, so treat small gaps as noise):

* **Structure-aware chunking is a real gain.** Recall@10 rises from 0.385 to 0.549
  (+0.164, paired bootstrap 95% CI +0.04 to +0.30) and MRR from 0.197 to 0.311. The
  structured chunker also changes two things at once, chunk boundaries and the embedded
  context header, so milestone 2 will separate them with a header-only ablation.
* **The dominant failure is the year, not the company.** With the structured chunks, 99% of
  the top 10 come from the right company but only 53% from the right filing: each company
  has three near-identical annual reports, and "fiscal 2025" in a query barely moves a dense
  embedding. Of the 30 questions with incomplete recall@10, 11 have a wrong-year chunk at
  rank 1 and 19 the right filing but the wrong passage. Metadata filtering on ticker and
  year extracted from the query is the obvious next lever.
* **Questions that need two companies are the weakest** (recall@10 0.21 for comparisons):
  one query vector lands near one company's passages. That is the case for query
  decomposition.
* **Numbers in tables are hard for dense retrieval alone** (numeric recall@10 0.575).
  Exact tokens like "Total Backlog" or "Keytruda" are what BM25 is good at, which is the
  case for hybrid search.
* Latency is the median per query including query embedding, on 4 vCPUs with no load.
<!-- /results:notes -->

## How it works

```
EDGAR ──► download ──► parse ──► chunk ──► embed ──► Postgres + pgvector ──► retrieve ──► eval
          (cached,     (items,   (fixed |  (local     (one partition and        (dense
           rate-       pages,    struct-   ONNX,      HNSW index per            baseline)
           limited)    tables)   ured)     CPU)       chunking strategy)
```

| Stage | Module | What it does |
|---|---|---|
| Download | `tenk.ingest.edgar` | Polite EDGAR client: declared User-Agent, rate limit, retries, on-disk cache. |
| Parse | `tenk.ingest.parse` | Inline-XBRL HTML to ordered text and table blocks with page, 10-K Item and sub-heading. |
| Chunk | `tenk.ingest.chunk` | Two strategies, so their effect can be measured (below). |
| Index | `tenk.ingest.pipeline` | Incremental: a filing is re-chunked only when its bytes, the parser, the chunker or the model change. |
| Retrieve | `tenk.retrieval.dense` | The baseline every later retriever is measured against. |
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
  chunks, vectors and (next milestone) the full-text index for BM25-style search, so hybrid
  retrieval is a SQL query rather than two systems to keep in sync. Chunks are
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
`uv run tenk eval`. `uv run tenk search "question"` prints the baseline's top hits.

Indexing all 112,801 chunks (both strategies) took about 70 minutes on 4 CPU cores.

## Known limitations

* Item labels are missing for GE Aerospace and Intel (see above).
* Tables are rendered as Markdown rows; multi-level column headers are flattened, so a number
  is retrievable but its column can be ambiguous without the header row.
* The golden set was written by one person against filings they had read, so it can lean
  toward facts stated in a single sentence. Multi-hop and comparison questions are the
  counterweight, and it will grow.

## Roadmap

1. ~~Ingestion, naive baseline, evaluation harness~~ (this milestone)
2. Hybrid search (Postgres full-text + dense, reciprocal rank fusion), a cross-encoder
   reranker, metadata filters (ticker, year, Item) and query decomposition for multi-part
   questions, each measured against this baseline
3. Answers from Claude with inline citations to exact passages, and abstention when
   retrieval is weak; faithfulness and citation accuracy metrics
4. Demo UI showing the retrieval trace beside each answer
5. Deployment with streaming, caching, rate limits and a spend cap; write-up
