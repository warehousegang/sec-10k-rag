"""HTTP API. Retrieval only for now; answers and streaming come in milestone 3."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from tenk.config import get_settings
from tenk.ingest.chunk import CHUNKERS
from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

pool: ConnectionPool | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool
    pool = ConnectionPool(get_settings().database_url, min_size=1, max_size=4,
                          configure=register_vector)  # fmt: skip
    yield
    pool.close()


app = FastAPI(title="sec-10k-rag", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/search")
def search(
    q: str = Query(min_length=3, max_length=500),
    k: int = Query(10, ge=1, le=50),
    chunker: str = "structured",
    variant: str = DEFAULT_VARIANT,
) -> dict:
    """Retrieve passages for a question, with the per-stage trace."""
    if variant not in VARIANTS or chunker not in CHUNKERS:
        raise HTTPException(400, f"variant must be one of {list(VARIANTS)}")
    assert pool is not None
    with pool.connection() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant](chunker))
        hits = pipeline.search(q, k)
    return {
        "query": q,
        "retriever": pipeline.name,
        "scope": pipeline.last_trace.scope,
        "sub_searches": pipeline.last_trace.sub_searches,
        "hits": [h.__dict__ for h in hits],
    }
