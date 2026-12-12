"""The golden question set, and how a retrieved chunk is judged relevant.

Relevance is defined by *evidence*, not by chunk ids. Each answerable question lists one or
more evidence passages: the filing (ticker + fiscal year) and a short verbatim quote from it.
A retrieved chunk counts as relevant to an evidence item when it comes from that filing and
contains most of the quote. Because labels never reference chunk ids, the same golden set
scores every chunking strategy fairly, which is what makes chunking ablations possible.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

QUESTION_TYPES = {"factual", "numeric", "multi_hop", "comparison", "unanswerable"}
_TOKEN_RE = re.compile(r"[a-z0-9$%.]+")


@dataclass
class Evidence:
    ticker: str
    fiscal_year: int
    quote: str
    item: str | None = None


@dataclass
class GoldenQuestion:
    id: str
    question: str
    type: str
    answer: str
    evidence: list[Evidence] = field(default_factory=list)
    notes: str = ""

    @property
    def answerable(self) -> bool:
        return self.type != "unanswerable"


def load_golden(path: Path) -> list[GoldenQuestion]:
    raw = yaml.safe_load(path.read_text())
    questions = []
    for q in raw["questions"]:
        if q["type"] not in QUESTION_TYPES:
            raise ValueError(f"{q['id']}: unknown type {q['type']!r}")
        evidence = [Evidence(**e) for e in q.get("evidence", [])]
        if q["type"] != "unanswerable" and not evidence:
            raise ValueError(f"{q['id']}: answerable question without evidence")
        questions.append(
            GoldenQuestion(
                id=q["id"], question=q["question"], type=q["type"], answer=q.get("answer", ""),
                evidence=evidence, notes=q.get("notes", ""),
            )
        )  # fmt: skip
    ids = [q.id for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate question ids")
    return questions


def tokens(text: str) -> list[str]:
    # Strip thousands separators so "1,234" in a table matches "1,234" in a quote either way,
    # and sentence-final periods so a quote that stops mid-sentence still matches ("14.6"
    # keeps its decimal point).
    toks = (t.strip(".") for t in _TOKEN_RE.findall(text.lower().replace(",", "")))
    return [t for t in toks if t]


def _ngrams(toks: list[str], n: int) -> set[tuple[str, ...]]:
    if len(toks) < n:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i : i + n]) for i in range(len(toks) - n + 1)}


def quote_coverage(quote: str, passage: str, n: int = 3) -> float:
    """Fraction of the quote's word trigrams that appear in the passage (0..1)."""
    q = _ngrams(tokens(quote), n)
    if not q:
        return 0.0
    return len(q & _ngrams(tokens(passage), n)) / len(q)


def matches(evidence: Evidence, ticker: str, fiscal_year: int, text: str,
            threshold: float = 0.6) -> bool:  # fmt: skip
    """A chunk supports an evidence item if it is from the right filing and holds most of
    the quote. 0.6 tolerates a quote split across a chunk boundary or table re-flow."""
    if ticker != evidence.ticker or fiscal_year != evidence.fiscal_year:
        return False
    return quote_coverage(evidence.quote, text) >= threshold
