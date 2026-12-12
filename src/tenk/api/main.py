"""HTTP API and demo server.

    GET /api/config   variants the demo offers, example questions, what is indexed
    GET /api/ask      a streamed answer with its retrieval trace (server-sent events)
    GET /api/answer   the same answer as one JSON object
    GET /api/search   retrieval only, with the per-stage trace
    /                 the demo UI (web/dist), when it has been built

Every answered question logs one JSON line: variant, latency per stage, LLM cost and
whether the response came from cache.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from tenk.answer import DEFAULT_MIN_RERANK, Answer, Answerer
from tenk.config import get_settings
from tenk.ingest.chunk import CHUNKERS
from tenk.llm import ANSWER_MODEL
from tenk.retrieval.base import Hit
from tenk.retrieval.pipeline import (
    DEFAULT_VARIANT,
    RERANKERS,
    VARIANTS,
    RetrievalPipeline,
    Trace,
)

log = logging.getLogger("tenk.queries")  # one JSON line per answered question, on stderr
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

CHUNKER = "structured"
PASSAGES = 8  # passages given to the model
TRACE_DEPTH = 30  # candidates shown in the trace (the reranker's depth)

# Pipeline variants the demo offers, in the order the UI lists them. Recall@10 is on the
# 61 answerable golden questions (README, "Retrieval ablations").
DEMO_VARIANTS = {
    "hybrid+filters+rerank": {
        "label": "Full pipeline",
        "summary": "Scope filters, BM25 + dense fused with RRF, then a cross-encoder rerank.",
        "recall_at_10": 0.746,
    },
    "hybrid+filters": {
        "label": "Hybrid, no rerank",
        "summary": "Scope filters, BM25 + dense fused with RRF. No reranker.",
        "recall_at_10": 0.705,
    },
    "dense+filters": {
        "label": "Dense + filters",
        "summary": "Embedding search restricted to the filings the question names.",
        "recall_at_10": 0.713,
    },
    "dense": {
        "label": "Dense baseline",
        "summary": "Plain top-k cosine similarity over every chunk. The milestone 1 baseline.",
        "recall_at_10": 0.549,
    },
}

# Answered correctly in the evaluation runs (eval/results/answers), so their responses are
# cached for the full pipeline; the last two test abstention.
EXAMPLES = [
    "Which had the larger order backlog at the end of 2025, Boeing or Caterpillar?",
    "How did Microsoft's full-time headcount change from June 2025 to June 2026?",
    "How did AbbVie's newer immunology drug offset Humira's decline in 2025?",
    "Why did Nike's operating overhead expense fall in fiscal 2025?",
    "Which Honeywell business was spun off in 2025, and under what name?",
    "How many Cybertrucks did Tesla deliver in 2025?",
    "What was Ford Motor Company's total revenue in 2025?",
]

pool: ConnectionPool | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool
    pool = ConnectionPool(get_settings().database_url, min_size=1, max_size=4,
                          configure=register_vector)  # fmt: skip
    yield
    pool.close()


app = FastAPI(title="sec-10k-rag", lifespan=lifespan)


class _RetrievalCache:
    """LRU of (variant, question) -> hits and trace. Retrieval is deterministic for a given
    index, and the reranker is the slowest stage (~1.5 s on CPU), so repeats skip it."""

    def __init__(self, size: int = 256):
        self.size = size
        self._items: OrderedDict[tuple[str, str], tuple[list[Hit], Trace]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, str]) -> tuple[list[Hit], Trace] | None:
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return copy.deepcopy(self._items[key])

    def put(self, key: tuple[str, str], value: tuple[list[Hit], Trace]) -> None:
        with self._lock:
            self._items[key] = copy.deepcopy(value)
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)


retrieval_cache = _RetrievalCache()


def _retrieve(q: str, variant: str, k: int) -> tuple[list[Hit], Trace, bool]:
    """Hits and trace for a question; the bool says whether they came from the cache."""
    key = (variant, " ".join(q.split()))
    if k <= TRACE_DEPTH and (cached := retrieval_cache.get(key)):
        return cached[0][:k], cached[1], True
    assert pool is not None
    with pool.connection() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant](CHUNKER))
        hits = pipeline.search(q, max(k, TRACE_DEPTH))
    retrieval_cache.put(key, (hits, pipeline.last_trace))
    return hits[:k], pipeline.last_trace, False


def _check_variant(variant: str) -> None:
    if variant not in VARIANTS:
        raise HTTPException(400, f"variant must be one of {list(VARIANTS)}")


def _candidate(rank: int, h: Hit, sent: bool) -> dict:
    d = {k: v for k, v in h.__dict__.items() if k not in {"debug", "accession"}}
    return {**d, "rank": rank, "sent_to_model": sent, "scores": h.debug}


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/config")
def config() -> dict:
    assert pool is not None
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT ticker, min(company), array_agg(fiscal_year ORDER BY fiscal_year) "
            "FROM documents GROUP BY ticker ORDER BY ticker"
        ).fetchall()
    return {
        "default_variant": DEFAULT_VARIANT,
        "variants": [{"id": k, **v} for k, v in DEMO_VARIANTS.items()],
        "examples": EXAMPLES,
        "answer_model": ANSWER_MODEL,
        "passages": PASSAGES,
        "min_rerank": DEFAULT_MIN_RERANK,
        "companies": [{"ticker": t, "name": n, "fiscal_years": ys} for t, n, ys in rows],
    }


@app.get("/api/search")
def search(
    q: str = Query(min_length=3, max_length=500),
    k: int = Query(10, ge=1, le=50),
    chunker: str = CHUNKER,
    variant: str = DEFAULT_VARIANT,
) -> dict:
    """Retrieve passages for a question, with the per-stage trace."""
    _check_variant(variant)
    if chunker not in CHUNKERS:
        raise HTTPException(400, f"chunker must be one of {list(CHUNKERS)}")
    assert pool is not None
    with pool.connection() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant](chunker))
        hits = pipeline.search(q, k)
    trace = pipeline.last_trace
    return {
        "query": q,
        "retriever": pipeline.name,
        "scope": trace.scope,
        "sub_searches": trace.sub_searches,
        "timings_ms": trace.timings_ms,
        "hits": [h.__dict__ for h in hits],
    }


def _log(q: str, variant: str, answer: Answer, trace: Trace, total_ms: float) -> dict:
    cost = answer.llm.cost_usd + trace.llm.cost_usd
    record = {"q": q, "variant": variant, "abstained": answer.abstained,
              "abstain_reason": answer.abstain_reason, "cost_usd": round(cost, 6),
              "llm_cached": answer.llm.cached > 0, "llm_calls": answer.llm.calls,
              "timings_ms": {**trace.timings_ms, "generate": round(answer.latency_ms, 1)},
              "latency_ms": round(total_ms)}  # fmt: skip
    log.info(json.dumps(record))
    return record


@app.get("/api/answer")
def answer(
    q: str = Query(min_length=3, max_length=500),
    variant: str = DEFAULT_VARIANT,
) -> dict:
    """Answer a question from the filings, with citations and the retrieval trace."""
    _check_variant(variant)
    start = time.perf_counter()
    hits, trace, _ = _retrieve(q, variant, PASSAGES)
    result = Answerer().answer(q, hits)
    record = _log(q, variant, result, trace, (time.perf_counter() - start) * 1000)
    return {
        **result.to_dict(),
        "retriever": VARIANTS[variant](CHUNKER).name,
        "scope": trace.scope,
        "hits": [h.__dict__ for h in hits],
        "cost_usd": record["cost_usd"],
    }


def _sse(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _ask_events(q: str, variant: str) -> Iterator[str]:
    start = time.perf_counter()
    try:
        hits, trace, cached = _retrieve(q, variant, TRACE_DEPTH)
        config = VARIANTS[variant](CHUNKER)
        yield _sse("retrieval", {
            "variant": variant,
            "retriever": config.name,
            "stages": {"dense": config.dense, "bm25": config.sparse, "scope": bool(config.scope),
                       "rerank": RERANKERS.get(config.rerank or "")},
            "scope": trace.scope,
            "sub_searches": trace.sub_searches,
            "timings_ms": trace.timings_ms,
            "retrieval_cached": cached,
            "candidates": [_candidate(i, h, i <= PASSAGES) for i, h in enumerate(hits, 1)],
        })  # fmt: skip
        answerer = Answerer()
        for kind, value in answerer.stream(q, hits):
            if kind == "delta":
                yield _sse("delta", {"text": value})
            elif kind == "segment":
                yield _sse("segment", value)
            elif kind == "answer":
                record = _log(q, variant, value, trace, (time.perf_counter() - start) * 1000)
                yield _sse("done", {
                    "text": value.text,
                    "abstained": value.abstained,
                    "abstain_reason": value.abstain_reason,
                    "citations": [asdict(c) for c in value.citations],
                    "top_rerank": value.top_rerank,
                    "min_rerank": answerer.min_rerank,
                    "model": answerer.model,
                    "llm_cached": record["llm_cached"],
                    "llm_calls": record["llm_calls"],
                    "cost_usd": record["cost_usd"],
                    "timings_ms": record["timings_ms"],
                    "latency_ms": record["latency_ms"],
                })  # fmt: skip
    except Exception:
        log.exception("ask failed: %s", q)
        yield _sse("error", {"message": "Something went wrong answering this question."})


@app.get("/api/ask")
def ask(
    q: str = Query(min_length=3, max_length=500),
    variant: str = DEFAULT_VARIANT,
) -> StreamingResponse:
    """Server-sent events: `retrieval` (scope and the ranked candidates with per-stage
    scores), then `delta` text and `segment` (a finished span with its citations) as the
    answer streams, then `done` (citations, abstention, cost, latency) or `error`."""
    _check_variant(variant)
    return StreamingResponse(
        _ask_events(q, variant),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# The built frontend (cd web && npm run build). Mounted last so /api routes win.
if get_settings().web_dir.is_dir():
    app.mount("/", StaticFiles(directory=get_settings().web_dir, html=True), name="web")
