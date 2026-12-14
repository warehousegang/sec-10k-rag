"""HTTP API and demo server.

    GET /api/config   variants the demo offers, example questions, what is indexed
    GET /api/ask      a streamed answer with its retrieval trace (server-sent events)
    GET /api/answer   the same answer as one JSON object
    GET /api/search   retrieval only, with the per-stage trace
    POST /api/voice/ask   a short spoken answer with its sources, for the voice page
    POST /api/voice/session   a short-lived OpenAI Realtime key, or "browser" voice
    GET /api/stats   today's spend against the budget, question count, latency percentiles
    /                 the demo UI (web/dist), when it has been built

Every answered question logs one JSON line: variant, latency per stage, LLM cost and
whether the response came from cache. Questions are rate limited per client, capped in
number in flight, and refused (except cached ones) once the daily API budget is spent.
"""

from __future__ import annotations

import copy
import json
import logging
import random
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from importlib.resources import files
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, StringConstraints

from tenk import retell
from tenk.answer import DEFAULT_MIN_RERANK, Answer, Answerer, DeclineNote, coverage_note
from tenk.config import get_settings
from tenk.embed import embed_query, onnx_threads
from tenk.guard import BudgetExceeded, Gate, Ledger, RateLimiter, today
from tenk.ingest.chunk import CHUNKERS
from tenk.llm import ANSWER_MODEL, get_llm
from tenk.realtime import VoiceSessions
from tenk.retrieval.base import Hit
from tenk.retrieval.pipeline import (
    DEFAULT_VARIANT,
    RERANKERS,
    VARIANTS,
    RetrievalPipeline,
    Trace,
    _cross_encoder,
)
from tenk.retrieval.query import find_companies
from tenk.voice import to_speech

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

BUSY = "The demo is busy with other questions right now. Try again in a few seconds."


class Busy(Exception):
    pass


OVER_BUDGET = ("The demo has used today's API budget, so it can only answer questions it has "
               "answered before, such as the examples. It resets at midnight UTC.")  # fmt: skip

settings = get_settings()
# More examples, grouped, all answered from the response cache (`tenk examples` picks them).
EXAMPLE_GROUPS = json.loads(files("tenk.api").joinpath("examples.json").read_text())

# Example questions by company, for "try instead" suggestions after a decline.
ANSWERABLE_EXAMPLES = [q for g in EXAMPLE_GROUPS if g["id"] != "decline" for q in g["questions"]]
EXAMPLES_BY_TICKER: dict[str, list[str]] = {}
for _q in ANSWERABLE_EXAMPLES:
    for _t in find_companies(_q):
        EXAMPLES_BY_TICKER.setdefault(_t, []).append(_q)

pool: ConnectionPool | None = None
coverage = ""
ledger: Ledger | None = None
limiter = RateLimiter({60: settings.rate_limit_per_minute, 86400: settings.rate_limit_per_day})
voice_limiter = RateLimiter({86400: settings.voice_rate_limit_per_day})
voice_sessions = VoiceSessions(settings)
retell_calls = retell.CallQuestions()
gate = Gate(settings.max_concurrent_questions, settings.queue_seconds)
recent: deque[dict] = deque(maxlen=2000)  # recent log records, for /api/stats


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool, ledger, coverage
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=4,
                          configure=register_vector)  # fmt: skip
    with pool.connection() as conn:
        coverage = coverage_note(conn)
    ledger = Ledger(settings.data_dir / "spend.sqlite", settings.daily_budget_usd)
    get_llm().ledger = ledger
    # Load both ONNX models now rather than on the first visitor's question (~4 s).
    embed_query("warm up")
    list(_cross_encoder(RERANKERS["minilm"]).rerank("warm up", ["warm up"]))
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
    with gate.slot(Busy()):
        # Someone asking the same question may have filled the cache while this one waited.
        if k <= TRACE_DEPTH and (cached := retrieval_cache.get(key)):
            return cached[0][:k], cached[1], True
        with pool.connection() as conn:
            pipeline = RetrievalPipeline(conn, VARIANTS[variant](CHUNKER))
            hits = pipeline.search(q, max(k, TRACE_DEPTH))
    retrieval_cache.put(key, (hits, pipeline.last_trace))
    return hits[:k], pipeline.last_trace, False


def suggestions(q: str, n: int = 3) -> list[str]:
    """Answerable example questions about the companies a declined question names (all
    cached, so instant and free), topped up with others."""
    picks = [x for t in find_companies(q) for x in EXAMPLES_BY_TICKER.get(t, [])]
    rest = [x for x in ANSWERABLE_EXAMPLES if x not in picks]
    random.shuffle(picks)
    random.shuffle(rest)
    return list(dict.fromkeys(picks + rest))[:n]


def _decline(q: str, answerer: Answerer, answer: Answer, hits: list[Hit]) -> dict:
    """The note shown with a decline: why, the closest cited fact, and questions to try."""
    try:
        note = answerer.explain_decline(q, answer, hits, coverage)
    except BudgetExceeded:
        note = DeclineNote("")  # the decline itself is still shown
    answer.llm.add(note.llm)
    return {"text": note.text, "segments": note.segments,
            "citations": [asdict(c) for c in note.citations],
            "suggestions": suggestions(q)}  # fmt: skip


def client_ip(request: Request) -> str:
    header = settings.client_ip_header
    value = request.headers.get(header, "") if header else ""
    if header.lower() == "x-forwarded-for":
        value = value.split(",")[-1]
    return value.strip() or (request.client.host if request.client else "unknown")


def _rate_limit(request: Request) -> None:
    if wait := limiter.hit(client_ip(request)):
        minutes = max(1, round(wait / 60))
        raise HTTPException(
            429,
            f"You've hit the demo's question limit. Try again in about {minutes} min.",
            headers={"Retry-After": str(int(wait) + 1)},
        )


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
        "example_groups": EXAMPLE_GROUPS,
        "answer_model": ANSWER_MODEL,
        "passages": PASSAGES,
        "min_rerank": DEFAULT_MIN_RERANK,
        "companies": [{"ticker": t, "name": n, "fiscal_years": ys} for t, n, ys in rows],
    }


@app.get("/api/stats")
def stats() -> dict:
    """Spend against today's budget and latency over recent questions (since last restart)."""
    spent, calls = ledger.spent() if ledger else (0.0, 0)
    todays = [r for r in recent if r["day"] == today()]
    lat = sorted(r["latency_ms"] for r in todays if not r["llm_cached"])

    def pct(p: float) -> int | None:
        return lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None

    return {
        "day": today(),
        "spent_usd": round(spent, 4),
        "paid_calls": calls,
        "daily_budget_usd": settings.daily_budget_usd,
        "questions": len(todays),
        "served_from_cache": sum(r["llm_cached"] for r in todays),
        "abstained": sum(r["abstained"] for r in todays),
        "latency_ms_uncached": {"p50": pct(0.5), "p95": pct(0.95), "n": len(lat)},
        "onnx_threads": onnx_threads(),
    }


@app.get("/api/search")
def search(
    request: Request,
    q: str = Query(min_length=3, max_length=500),
    k: int = Query(10, ge=1, le=50),
    chunker: str = CHUNKER,
    variant: str = DEFAULT_VARIANT,
) -> dict:
    """Retrieve passages for a question, with the per-stage trace."""
    _check_variant(variant)
    if chunker not in CHUNKERS:
        raise HTTPException(400, f"chunker must be one of {list(CHUNKERS)}")
    _rate_limit(request)
    assert pool is not None
    try:
        with gate.slot(Busy()), pool.connection() as conn:
            pipeline = RetrievalPipeline(conn, VARIANTS[variant](chunker))
            hits = pipeline.search(q, k)
    except Busy as e:
        raise HTTPException(503, BUSY) from e
    trace = pipeline.last_trace
    return {
        "query": q,
        "retriever": pipeline.name,
        "scope": trace.scope,
        "sub_searches": trace.sub_searches,
        "timings_ms": trace.timings_ms,
        "hits": [h.__dict__ for h in hits],
    }


def _log(
    q: str, variant: str, answer: Answer, trace: Trace, total_ms: float, channel: str | None = None
) -> dict:
    cost = answer.llm.cost_usd + trace.llm.cost_usd
    record = {"q": q, "variant": variant, "abstained": answer.abstained,
              "abstain_reason": answer.abstain_reason, "cost_usd": round(cost, 6),
              "llm_cached": 0 < answer.llm.calls == answer.llm.cached,
              "llm_calls": answer.llm.calls,
              "timings_ms": {**trace.timings_ms, "generate": round(answer.latency_ms, 1)},
              "latency_ms": round(total_ms)}  # fmt: skip
    if channel:
        record["channel"] = channel
    log.info(json.dumps(record))
    recent.append({**record, "day": today()})
    return record


@app.get("/api/answer")
def answer(
    request: Request,
    q: str = Query(min_length=3, max_length=500),
    variant: str = DEFAULT_VARIANT,
) -> dict:
    """Answer a question from the filings, with citations and the retrieval trace."""
    _check_variant(variant)
    _rate_limit(request)
    start = time.perf_counter()
    try:
        hits, trace, _ = _retrieve(q, variant, PASSAGES)
        answerer = Answerer()
        result = answerer.answer(q, hits)
        decline = _decline(q, answerer, result, hits) if result.abstained else None
    except Busy as e:
        raise HTTPException(503, BUSY) from e
    except BudgetExceeded as e:
        raise HTTPException(503, OVER_BUDGET) from e
    record = _log(q, variant, result, trace, (time.perf_counter() - start) * 1000)
    return {
        **result.to_dict(),
        "decline": decline,
        "retriever": VARIANTS[variant](CHUNKER).name,
        "scope": trace.scope,
        "hits": [h.__dict__ for h in hits],
        "cost_usd": record["cost_usd"],
    }


VOICE_LIMIT = "You've asked a lot today. Try again tomorrow, or type your question instead."
VOICE_BUSY = BUSY
VOICE_OVER_BUDGET = ("The demo has used today's API budget, so it can only answer questions it "
                     "has answered before. It resets at midnight, London time.")  # fmt: skip
VOICE_ERROR = "Sorry, something went wrong. Try again in a moment."


class VoiceQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


def _voice_error(status: int, spoken: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"spoken": spoken}, status_code=status, headers=headers)


@app.post("/api/voice/ask")
def voice_ask(body: VoiceQuestion, request: Request) -> JSONResponse:
    """A short answer for the voice page: `spoken` for the speech engine, `text` and
    `citations` for the screen. Same pipeline, cache, limits and budget as /api/answer."""
    q, ip = body.question, client_ip(request)
    wait = limiter.hit(ip) or voice_limiter.hit(ip)
    if wait:
        return _voice_error(429, VOICE_LIMIT, {"Retry-After": str(int(wait) + 1)})
    start = time.perf_counter()
    try:
        hits, trace, _ = _retrieve(q, DEFAULT_VARIANT, PASSAGES)
        answerer = Answerer()
        result = answerer.answer(q, hits)
        decline = _decline(q, answerer, result, hits) if result.abstained else None
    except Busy:
        return _voice_error(503, VOICE_BUSY)
    except BudgetExceeded:
        return _voice_error(503, VOICE_OVER_BUDGET)
    except Exception:
        log.exception("voice ask failed: %s", q)
        return _voice_error(500, VOICE_ERROR)
    record = _log(q, DEFAULT_VARIANT, result, trace, (time.perf_counter() - start) * 1000, "voice")
    if decline:
        text = decline["text"] or result.text
        cites, tips = decline["citations"], decline["suggestions"]
    else:
        text, cites, tips = result.text, [asdict(c) for c in result.citations], []
    spoken = to_speech(text, abstained=result.abstained, has_citations=bool(cites),
                       suggestion=tips[0] if tips else None)  # fmt: skip
    fields = ("n", "ticker", "fiscal_year", "item", "page", "url")
    return JSONResponse({
        "spoken": spoken,
        "text": text,
        "abstained": result.abstained,
        "citations": [{k: c[k] for k in fields} for c in cites],
        "suggestions": tips,
        "latency_ms": record["latency_ms"],
        "cost_usd": record["cost_usd"],
    })  # fmt: skip


@app.post("/api/voice/session")
def voice_session(request: Request) -> dict:
    """Mode for the voice page: a short-lived OpenAI Realtime key, or `browser` voice. The
    request body is ignored: model, instructions and tool are fixed on the server."""
    return voice_sessions.create(client_ip(request))


@app.post("/api/voice/retell/tool")
async def voice_retell_tool(request: Request) -> Response:
    """The Retell agent's `ask_10k` function. Only requests signed by Retell are answered;
    same pipeline, cache and daily budget as /api/voice/ask."""
    if not retell.enabled(settings):
        raise HTTPException(404)
    raw = (await request.body()).decode("utf-8", errors="replace")
    key = settings.retell_api_key.get_secret_value()
    header = request.headers.get("X-Retell-Signature", "")
    if not retell.verify_signature(raw, header, key, int(time.time() * 1000)):
        return Response(status_code=401)
    parsed = retell.parse_question(raw)
    if parsed is None:
        return JSONResponse({"error": "unsupported"}, status_code=400)
    return await run_in_threadpool(_retell_answer, *parsed)


def _retell_say(spoken: str) -> JSONResponse:
    return JSONResponse({"answer": spoken, "text": spoken, "abstained": False, "citations": []})


def _retell_answer(call_id: str, q: str) -> JSONResponse:
    if not retell_calls.hit(call_id):
        return _retell_say(VOICE_LIMIT)
    start = time.perf_counter()
    try:
        hits, trace, _ = _retrieve(q, DEFAULT_VARIANT, PASSAGES)
        answerer = Answerer()
        result = answerer.answer(q, hits)
        decline = _decline(q, answerer, result, hits) if result.abstained else None
    except Busy:
        return _retell_say(VOICE_BUSY)
    except BudgetExceeded:
        return _retell_say(VOICE_OVER_BUDGET)
    except Exception:
        log.exception("retell tool failed: %s", q)
        return _retell_say(VOICE_ERROR)
    _log(q, DEFAULT_VARIANT, result, trace, (time.perf_counter() - start) * 1000, "voice-retell")
    if decline:
        text, cites = decline["text"] or result.text, decline["citations"]
        tip = decline["suggestions"][0] if decline["suggestions"] else None
    else:
        text, cites, tip = result.text, [asdict(c) for c in result.citations], None
    spoken = to_speech(text, abstained=result.abstained, has_citations=bool(cites),
                       suggestion=tip)  # fmt: skip
    fields = ("n", "ticker", "fiscal_year", "item", "page", "url")
    return JSONResponse(retell.fit_response({
        "answer": spoken,
        "text": text,
        "abstained": result.abstained,
        "citations": [{k: c[k] for k in fields} for c in cites],
    }))  # fmt: skip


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
                decline = _decline(q, answerer, value, hits) if value.abstained else None
                record = _log(q, variant, value, trace, (time.perf_counter() - start) * 1000)
                yield _sse("done", {
                    "text": value.text,
                    "abstained": value.abstained,
                    "abstain_reason": value.abstain_reason,
                    "decline": decline,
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
    except Busy:
        log.warning("busy, refused: %s", q)
        yield _sse("error", {"message": BUSY})
    except BudgetExceeded:
        log.warning("over budget, refused: %s", q)
        yield _sse("error", {"message": OVER_BUDGET})
    except Exception:
        log.exception("ask failed: %s", q)
        yield _sse("error", {"message": "Something went wrong answering this question."})


@app.get("/api/ask")
def ask(
    request: Request,
    q: str = Query(min_length=3, max_length=500),
    variant: str = DEFAULT_VARIANT,
) -> StreamingResponse:
    """Server-sent events: `retrieval` (scope and the ranked candidates with per-stage
    scores), then `delta` text and `segment` (a finished span with its citations) as the
    answer streams, then `done` (citations, abstention, cost, latency) or `error`."""
    _check_variant(variant)
    _rate_limit(request)
    return StreamingResponse(
        _ask_events(q, variant),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# The built frontend (cd web && npm run build). Mounted last so /api routes win.
if settings.web_dir.is_dir():
    app.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
