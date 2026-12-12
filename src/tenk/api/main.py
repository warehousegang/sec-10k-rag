"""HTTP API. Milestone 1 exposes retrieval only; answers, streaming and the trace come later."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Query
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from tenk.config import get_settings
from tenk.retrieval.dense import DenseRetriever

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
def search(q: str = Query(min_length=3, max_length=500), k: int = Query(10, ge=1, le=50),
           chunker: str = "structured") -> dict:  # fmt: skip
    assert pool is not None
    with pool.connection() as conn:
        hits = DenseRetriever(conn, chunker).search(q, k)
    return {"query": q, "retriever": f"dense[{chunker}]", "hits": [h.__dict__ for h in hits]}
