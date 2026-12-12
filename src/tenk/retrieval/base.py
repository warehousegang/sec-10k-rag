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


HIT_COLUMNS = """c.id, d.ticker, d.company, d.fiscal_year, d.accession, c.item, c.heading,
c.page_start, c.page_end, c.kind, c.text, d.url"""


def row_to_hit(row, score: float) -> Hit:
    (chunk_id, ticker, company, fy, accession, item, heading, p0, p1, kind, text, url) = row
    return Hit(chunk_id, score, ticker, company, fy, accession, item, heading, p0, p1, kind,
               text, url)  # fmt: skip
