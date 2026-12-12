"""Dense retrieval: cosine similarity over chunk embeddings.

Unfiltered, this is the milestone-1 baseline every later retriever is measured against.
With a document filter it runs an exact scan over just those filings' chunks: pgvector 0.6's
HNSW index filters *after* the approximate search, so a selective filter (one company, one
year: a few hundred chunks out of 66,000) could otherwise return fewer than k rows.
"""

from __future__ import annotations

import psycopg

from tenk.embed import embed_query
from tenk.retrieval.base import HIT_COLUMNS, Hit, row_to_hit


class DenseRetriever:
    def __init__(self, conn: psycopg.Connection, chunker: str = "structured", ef_search: int = 100):
        self.conn = conn
        self.chunker = chunker
        self.name = f"dense[{chunker}]"
        self.conn.execute(f"SET hnsw.ef_search = {int(ef_search)}")

    def search(self, query: str, k: int = 10, doc_ids: list[int] | None = None) -> list[Hit]:
        q = embed_query(query)
        if doc_ids is None:
            sql = f"""
                SELECT {HIT_COLUMNS}, 1 - (c.embedding <=> %(q)s) AS score
                FROM chunks c JOIN documents d ON d.id = c.doc_id
                WHERE c.chunker = %(chunker)s
                ORDER BY c.embedding <=> %(q)s
                LIMIT %(k)s
            """
        else:
            sql = f"""
                WITH scoped AS MATERIALIZED (
                    SELECT id, embedding <=> %(q)s AS distance
                    FROM chunks
                    WHERE chunker = %(chunker)s AND doc_id = ANY(%(doc_ids)s)
                )
                SELECT {HIT_COLUMNS}, 1 - s.distance AS score
                FROM scoped s
                JOIN chunks c ON c.chunker = %(chunker)s AND c.id = s.id
                JOIN documents d ON d.id = c.doc_id
                ORDER BY s.distance
                LIMIT %(k)s
            """
        params = {"q": q, "chunker": self.chunker, "k": k, "doc_ids": doc_ids}
        rows = self.conn.execute(sql, params).fetchall()
        return [row_to_hit(r[:-1], float(r[-1]), stage="dense") for r in rows]
