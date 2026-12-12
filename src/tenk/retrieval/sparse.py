"""Sparse retrieval: Okapi BM25 over chunk text (bm25s, English stemming and stopwords).

Postgres full-text ranking (ts_rank) is not BM25: it has no inverse document frequency and
no length normalisation comparable to BM25's, which matters on a corpus where "revenue" is
on every page and "Keytruda" is on a handful. So the sparse side is a real BM25 index, built
from the chunks table and cached on disk. It indexes the same text that is embedded, so the
structured chunker's context header (company, fiscal year, Item) is searchable too.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

import bm25s
import numpy as np
import psycopg
import Stemmer

from tenk.config import get_settings
from tenk.retrieval.base import Hit, fetch_hits

log = logging.getLogger(__name__)
_THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3})")
_STEMMER = Stemmer.Stemmer("english")


def _tokenize(texts: list[str]):
    texts = [_THOUSANDS_RE.sub("", t) for t in texts]  # "1,576,000" -> one token
    return bm25s.tokenize(texts, stopwords="en", stemmer=_STEMMER, show_progress=False)


class _Index:
    def __init__(self, bm25: bm25s.BM25, chunk_ids: np.ndarray, doc_ids: np.ndarray):
        self.bm25, self.chunk_ids, self.doc_ids = bm25, chunk_ids, doc_ids


def _index_dir(chunker: str, fingerprint: str) -> Path:
    return get_settings().data_dir / "bm25" / f"{chunker}-{fingerprint}"


@lru_cache(maxsize=4)
def _load_index(dsn: str, chunker: str) -> _Index:
    with psycopg.connect(dsn) as conn:
        n, max_id = conn.execute(
            "SELECT count(*), coalesce(max(id), 0) FROM chunks WHERE chunker = %s", (chunker,)
        ).fetchone()
        folder = _index_dir(chunker, f"{n}-{max_id}")
        if (folder / "chunk_ids.npy").exists():
            bm25 = bm25s.BM25.load(str(folder))
            return _Index(bm25, np.load(folder / "chunk_ids.npy"), np.load(folder / "doc_ids.npy"))
        log.info("building BM25 index for %s (%d chunks)", chunker, n)
        rows = conn.execute(
            "SELECT id, doc_id, embed_text FROM chunks WHERE chunker = %s ORDER BY id", (chunker,)
        ).fetchall()
    chunk_ids = np.array([r[0] for r in rows], dtype=np.int64)
    doc_ids = np.array([r[1] for r in rows], dtype=np.int32)
    bm25 = bm25s.BM25()
    bm25.index(_tokenize([r[2] for r in rows]), show_progress=False)
    folder.mkdir(parents=True, exist_ok=True)
    bm25.save(str(folder))
    np.save(folder / "chunk_ids.npy", chunk_ids)
    np.save(folder / "doc_ids.npy", doc_ids)
    return _Index(bm25, chunk_ids, doc_ids)


class SparseRetriever:
    def __init__(self, conn: psycopg.Connection, chunker: str = "structured"):
        self.conn = conn
        self.chunker = chunker
        self.name = f"bm25[{chunker}]"
        self.index = _load_index(get_settings().database_url, chunker)

    def scores(self, query: str) -> np.ndarray:
        tokens = _tokenize([query])
        vocab = {v: k for k, v in tokens.vocab.items()}
        words = [vocab[i] for i in tokens.ids[0]]
        return self.index.bm25.get_scores(words)

    def search(self, query: str, k: int = 10, doc_ids: list[int] | None = None) -> list[Hit]:
        scores = self.scores(query)
        if doc_ids is not None:
            scores = np.where(np.isin(self.index.doc_ids, doc_ids), scores, -np.inf)
        k = min(k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        top = [i for i in top if scores[i] > 0]
        ids = [int(self.index.chunk_ids[i]) for i in top]
        hits = fetch_hits(self.conn, self.chunker, ids)
        out = []
        for i, cid in zip(top, ids, strict=True):
            h = hits[cid]
            h.score = float(scores[i])
            h.debug["bm25"] = round(h.score, 4)
            out.append(h)
        return out
