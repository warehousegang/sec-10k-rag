# What 150 annual reports taught me about RAG

*Thomas Howard · December 2026 · 7-minute read*

Most retrieval-augmented generation demos are a vector database wired to a chatbot. They work
on the demo question and nobody knows how often they work on the next one. I wanted to build
one where every design choice had a number behind it, including the choices that didn't
work. This is the story of that build: question answering over the SEC 10-K filings of 50
large US companies, three years each.

**[Try the live demo](https://sec-10k-rag-production.up.railway.app)** · [Code and full results on GitHub](https://github.com/warehousegang/sec-10k-rag)

![The demo: a cited answer beside the retrieval trace that produced it](demo-trace.png)

## Why 10-Ks

Annual reports are a good test because they're hostile in realistic ways. The 150 filings
come to about 18,000 pages of inline-XBRL HTML with roughly 16,800 tables. Their structure
is inconsistent. Banks bury their 10-Ks under thousands of other filings. IBM and Wells
Fargo put the financial statements in an exhibit. NVIDIA calls the year ending January 2026
"fiscal 2026" while Home Depot calls the year ending February 2026 "fiscal 2025". And the
questions people ask ("did Boeing or Caterpillar have the bigger backlog?") need a number
from a specific table in a specific year's report.

Every one of those quirks broke the first version of the parser. Each one is now handled
and covered by a test. That was the least glamorous part of the project and probably the
most important.

## Measure first

Before writing any retrieval logic beyond a baseline, I wrote 73 questions against the
filings: numeric lookups, comparisons, multi-hop questions spanning two reports, and 12
that can't be answered (Ford isn't in the corpus; Tesla doesn't disclose Cybertruck
deliveries). Each answerable question is labelled with verbatim quotes from the filing
rather than chunk IDs. That one decision made everything else possible. Because no label
refers to a chunk, the same questions can score any chunking strategy fairly.

The baseline was plain dense retrieval: embed the question, take the top 10 chunks by
cosine similarity. It found 55% of the evidence.

## What helped

**A one-line context header was the entire chunking gain.** I built a structure-aware
chunker that respects sections and paragraphs and keeps tables whole. It beat fixed
300-word windows by a lot. But when I separated the two changes, respecting boundaries did
nothing on its own. All of the gain (+0.19 recall@10) came from embedding a short header
with each chunk: company, fiscal year, 10-K Item and sub-heading. A table full of numbers
says little about what it is; the header tells the embedding model.

**Scope filters looked like the hero.** Reading the company and year out of the question
and restricting the search to those filings added +0.16 recall@10 on my question set.

**The cross-encoder reranker was the quiet winner.** It re-scores the top 30 candidates,
costs about 1.5 seconds on a CPU, and put a correct passage at rank 1 for 36% of
questions instead of 26%.

Together, the full pipeline took recall@10 from 0.549 to 0.746.

## What didn't

**Hybrid search didn't help.** Fusing BM25 keyword search with dense retrieval is standard
advice. Here it changed recall@10 by −0.008, inside the noise. It helped comparisons and
cost numeric questions about the same amount. I kept it in the trace so you can see it in
the demo, but I can't claim it earns its place.

**Query decomposition didn't help.** Splitting a comparison into one search per company
changed nothing. Once both reports were in the candidate pool, the misses were about which
passage, not which filing.

**And the hero didn't generalise.** This is the result I'm proudest of, because it's the
one a demo would hide. My question set was used to develop the pipeline, so I wrote two
more sets afterwards, from sections I hadn't looked at, and committed them before scoring
them. On the second, the full pipeline's gain shrank from +0.197 to +0.034, with a
confidence interval that includes zero. The scope rules had been fitted to my questions. A
year in a question often describes the fact rather than the report ("gas committed from
2024 through 2026" lives in the 2023 report), and a rule-based filter makes a confident
decision the question doesn't support.

![Left: recall@10 as each stage is added on the development set. Right: baseline vs full pipeline on each question set; the gain shrinks on questions written after the pipeline was frozen.](recall.png)

## Letting the model decide scope (and saying no)

The obvious fix was to let Claude Haiku decide which reports a question is about, and how
sure it is. I wrote down the variants and the decision rule before making the first model
call. The model fixed the case I targeted. But it also treated "in 2024" as uncertain,
since the next year's report also discusses 2024, so neighbouring reports crowded out the
evidence. MRR got worse on every question set. Under my own pre-registered rule, the rules
stayed the default. A cheaper hybrid (hard filters for explicit years, the model only for
described periods) is the next thing I'd try.

## Grounded answers

The top 8 passages go to Claude Sonnet as documents, so each citation carries the exact
text it points to and links to that sentence on sec.gov. The system declines when the
passages don't contain the answer.

It declined all 32 unanswerable questions, and 99–100% of the claims it made were supported
by the passages it was given. The cost of that caution is that it also declined 15% of the
answerable development questions. When I looked at why, 10 of the 15 were retrieval
failures (the evidence wasn't in the 8 passages), mostly the same paraphrase gap: the
question says "headcount", the filing says "employed approximately 223,000 people". So the
next gain in answer quality will come from retrieval, not from prompting.

| | Development set | Held-out set |
|---|---:|---:|
| Correct answers | 72% | 93% |
| Correct when it chose to answer | 85% | 96% |
| Unanswerable questions declined | 12 of 12 | 20 of 20 |
| Claims supported by the passages | 100% | 99% |
| Answerable questions wrongly declined | 15% | 3% |

The whole evaluation run, 152 questions answered and graded, cost $1.92.

## Showing the work

The demo puts the answer beside the retrieval trace: which companies and years it read
from the question, the 30 candidates with their dense rank, BM25 rank, fused score and
rerank score, the 8 that went to the model, and which ones it cited. A compare mode runs
the same question through the full pipeline and the baseline side by side. If you want to
see the scope filter help, or hurt, ask a question with a year in it.

![The same question through the full pipeline and the dense baseline, side by side](demo-compare.png)

## Running it in public

The demo runs as one container plus Postgres on Railway, for roughly $15–20 a month. Three
limits keep it cheap: a hard usage limit on the host, a monthly limit on a dedicated API
workspace, and a $2-a-day budget in the app itself. When the daily budget runs out, the
demo keeps answering anything it has answered before, because every model response is
cached by a hash of the request. That is also why re-running the whole evaluation costs
nothing. Visitors get 5 questions a minute, and each answer logs its latency per stage and
its cost. A fresh deploy restores a prebuilt index in under a minute instead of spending 70
minutes re-indexing.

## What I'd take to the next project

* **Write the questions first, and label evidence, not chunks.** It's what made every
  comparison here fair.
* **Hold some questions back, and write the decision rule down before you look.** Without
  the held-out set I'd be telling you the scope filters were worth +0.16.
* **Ablate one change at a time.** "Structured chunking helps" was true, and also wrong
  about why.
* **Most "standard" RAG components are hypotheses.** Hybrid search and query decomposition
  are good ideas that did nothing on this corpus. The reranker was the one stage that
  helped on every question set.

The code, the question sets and every results table are in the
[repository](https://github.com/warehousegang/sec-10k-rag).
