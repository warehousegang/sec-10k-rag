"""Shared retrieval types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Hit:
    chunk_id: int
    score: float
    ticker: str
    company: str
    fiscal_year: int
    accession: str
    item: str
    heading: str
    page_start: int
    page_end: int
    kind: str
    text: str
    url: str
    debug: dict = field(default_factory=dict)  # per-stage scores for the retrieval trace


class Retriever(Protocol):
    name: str

    def search(self, query: str, k: int = 10) -> list[Hit]: ...


def fetch_hits(conn, chunker: str, ids: list[int]) -> dict[int, Hit]:
    """Load chunks by id (score 0; callers set it)."""
    rows = conn.execute(
        f"""SELECT {HIT_COLUMNS} FROM chunks c JOIN documents d ON d.id = c.doc_id
            WHERE c.chunker = %s AND c.id = ANY(%s)""",
        (chunker, ids),
    ).fetchall()
    return {r[0]: row_to_hit(r, 0.0) for r in rows}


HIT_COLUMNS = """c.id, d.ticker, d.company, d.fiscal_year, d.accession, c.item, c.heading,
c.page_start, c.page_end, c.kind, c.text, d.url"""


def row_to_hit(row, score: float, stage: str | None = None) -> Hit:
    (chunk_id, ticker, company, fy, accession, item, heading, p0, p1, kind, text, url) = row
    hit = Hit(chunk_id, score, ticker, company, fy, accession, item, heading, p0, p1, kind,
              text, url)  # fmt: skip
    if stage:
        hit.debug[stage] = round(score, 4)
    return hit
