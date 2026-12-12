"""Baseline retriever: top-k cosine similarity over chunk embeddings, nothing else.

No query rewriting, no keyword signal, no metadata filters, no reranking. Every later
retriever is measured against this one.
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

    def search(self, query: str, k: int = 10) -> list[Hit]:
        q = embed_query(query)
        rows = self.conn.execute(
            f"""
            SELECT {HIT_COLUMNS}, 1 - (c.embedding <=> %(q)s) AS score
            FROM chunks c JOIN documents d ON d.id = c.doc_id
            WHERE c.chunker = %(chunker)s
            ORDER BY c.embedding <=> %(q)s
            LIMIT %(k)s
            """,
            {"q": q, "chunker": self.chunker, "k": k},
        ).fetchall()
        return [row_to_hit(r[:-1], float(r[-1])) for r in rows]
