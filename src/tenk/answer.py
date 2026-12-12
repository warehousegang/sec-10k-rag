"""Grounded answers: Claude answers from retrieved passages only, citing each claim.

Citations use the Messages API's document citations, not citation markers the model writes
itself: every retrieved passage goes in as its own document, and the API returns, for each
cited span of the answer, the exact text it quotes from which passage. So a citation can
only point at text that is really in a retrieved passage, and the link it renders opens the
filing on sec.gov scrolled to that sentence (a URL text fragment).

Abstention happens at two points:

1. Before generation, if the best reranker score is below a threshold chosen on the dev
   set, the system answers "I don't know" without calling the model. Weak retrieval is the
   cheapest and most reliable signal that the corpus does not hold the answer.
2. Otherwise the model is told to say it doesn't know when the passages don't contain the
   answer, and its reply is checked for that sentence.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import quote

from tenk.llm import ANSWER_MODEL, FAST_MODEL, CallStats, get_llm
from tenk.retrieval.base import Hit
from tenk.retrieval.query import find_companies

ABSTAIN = "I don't know based on the filings in this index."
# Reranker (ms-marco MiniLM cross-encoder) logit below which retrieval counts as weak.
# Chosen on the dev sets only (`tenk abstain-sweep`): the highest threshold that declines no
# answerable dev question. Most unanswerable questions retrieve on-topic passages with high
# scores, so this gate mainly saves the model call for off-corpus questions; the model's own
# abstention does most of the work.
DEFAULT_MIN_RERANK = -3.0

SYSTEM = f"""\
You answer questions about companies' SEC Form 10-K annual reports, using only the
passages provided with the question. Each passage is one document, titled with the company,
the fiscal year of the report and where in the report it comes from.

- Answer in at most four sentences, leading with the direct answer (the figure, the name,
  the reason). Include units, the period and the direction of a change.
- Every factual statement must be supported by the passages. Do not use outside knowledge,
  and do not compute figures the passages do not state unless the question asks for a
  comparison of figures that are each stated.
- If the passages do not contain the answer, reply with exactly: {ABSTAIN}
  Do the same when the question's premise is false or it asks about a company, period or
  document type that the passages do not cover. A related figure for a different period,
  segment or company is not an answer.
- Fiscal years are the companies' own labels; a report for fiscal year N also states
  figures for prior years."""


# After a decline, a second, cheap call says why in plain words and points at the closest
# thing the passages do say. It never changes the decision: the answer call above decides,
# and its prompt (and so every cached and evaluated answer) is untouched.
EXPLAIN_SYSTEM = """\
A question about companies' SEC Form 10-K annual reports could not be answered. Below are
the sections of the reports that match it best. {coverage}

Write at most two short sentences (under 60 words in all):
1. Why there is no answer. If the question assumes something (an event, deal, product or
   figure) that the reports never mention, name it, e.g. "Neither Apple's nor Netflix's
   2024 annual report mentions an acquisition between the two companies." If it asks about
   a company or year not covered here, or something the reports don't disclose, say so.
2. Optional: the single closest fact the reports state about the same company and the
   same thing the question asks about (the same metric for the nearest year, the total
   given instead of a breakdown). Cite it. Facts about other companies or other topics
   don't qualify; most of the time, write only the first sentence.

Rules: state only what the reports say, never outside knowledge or whether the premise is
true in the world. Every figure must come from the reports and be cited. Refer to them only
as "the reports", "the 10-K" or "<Company>'s <year> annual report", and to coverage as
"covered here" (never "excerpts", "passages", "sections", "documents" or "the index"), and
never refer to yourself. Accounting-policy boilerplate is not a useful closest fact.
Don't start with "I don't know"."""


@dataclass
class Citation:
    n: int  # the marker number shown in the answer text, [n]
    chunk_id: int
    ticker: str
    fiscal_year: int
    item: str
    page: int
    cited_text: str
    url: str  # the filing on sec.gov, with a text fragment that highlights the quote


@dataclass
class Answer:
    question: str
    text: str  # answer with [n] markers after each cited span
    abstained: bool
    abstain_reason: str | None  # "weak_retrieval" | "model" | None
    citations: list[Citation] = field(default_factory=list)
    # The answer as the API returned it: spans and the passages each one cites.
    segments: list[dict] = field(default_factory=list)
    passages: list[int] = field(default_factory=list)  # chunk ids given to the model
    top_rerank: float | None = None
    llm: CallStats = field(default_factory=CallStats)
    latency_ms: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DeclineNote:
    """Why there is no answer, with citations to the closest related passage, if any."""

    text: str
    segments: list[dict] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    llm: CallStats = field(default_factory=CallStats)


def coverage_note(conn) -> str:
    """One sentence naming every company and fiscal year in the index, for EXPLAIN_SYSTEM."""
    rows = conn.execute(
        "SELECT ticker, min(company), min(fiscal_year), max(fiscal_year) FROM documents "
        "GROUP BY ticker ORDER BY ticker"
    ).fetchall()
    names = "; ".join(f"{name} ({t}) FY{lo}-{hi}" for t, name, lo, hi in rows)
    n = len(rows)
    return f"The reports covered here are the 10-Ks of exactly these {n} companies: {names}."


def passage_title(h: Hit) -> str:
    where = f"Item {h.item}" if h.item else "report"
    pages = f"p. {h.page_start}" + (f"-{h.page_end}" if h.page_end != h.page_start else "")
    heading = f", {h.heading}" if h.heading else ""
    return (
        f"{h.company} ({h.ticker}) Form 10-K for fiscal {h.fiscal_year}, {where}{heading}, {pages}"
    )


def text_fragment_url(url: str, quote_text: str) -> str:
    """Link that opens the filing and highlights the quote (WICG URL text fragments).

    Uses textStart,textEnd with a few words each, which survives inline-XBRL markup
    splitting the quote across elements better than the full sentence would.
    """
    words = re.sub(r"\s+", " ", quote_text).strip().split(" ")
    if not words or not words[0]:
        return url

    def enc(ws: list[str]) -> str:
        return quote(" ".join(ws), safe="").replace("-", "%2D")

    if len(words) <= 8:
        return f"{url}#:~:text={enc(words)}"
    return f"{url}#:~:text={enc(words[:4])},{enc(words[-4:])}"


class Answerer:
    def __init__(self, model: str = ANSWER_MODEL, min_rerank: float | None = DEFAULT_MIN_RERANK,
                 effort: str = "medium", max_passages: int = 8):  # fmt: skip
        self.model = model
        self.min_rerank = min_rerank
        self.effort = effort
        self.max_passages = max_passages

    def _gate(self, question: str, hits: list[Hit]) -> tuple[list[Hit], Answer | None]:
        """The passages to send, or an abstention when retrieval is too weak to try."""
        hits = hits[: self.max_passages]
        top = top_rerank(hits)
        if not hits or (self.min_rerank is not None and top is not None and top < self.min_rerank):
            return hits, Answer(question, ABSTAIN, True, "weak_retrieval", top_rerank=top,
                                passages=[h.chunk_id for h in hits])  # fmt: skip
        return hits, None

    def _request(self, question: str, hits: list[Hit]) -> dict:
        documents = [
            {"type": "document", "source": {"type": "text", "media_type": "text/plain",
             "data": h.text}, "title": passage_title(h), "citations": {"enabled": True}}
            for h in hits
        ]  # fmt: skip
        question_block = {"type": "text", "text": question}
        return dict(
            model=self.model,
            max_tokens=4096,
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": [*documents, question_block]}],
            output_config={"effort": self.effort},
        )

    def answer(self, question: str, hits: list[Hit]) -> Answer:
        start = time.perf_counter()
        hits, declined = self._gate(question, hits)
        if declined:
            declined.latency_ms = (time.perf_counter() - start) * 1000
            return declined
        response, stats = get_llm().create(**self._request(question, hits))
        answer = self._parse(question, response, hits)
        answer.top_rerank, answer.llm = top_rerank(hits), stats
        answer.latency_ms = (time.perf_counter() - start) * 1000
        return answer

    def stream(self, question: str, hits: list[Hit]) -> Iterator[tuple[str, Any]]:
        """The answer as it is generated, for the demo UI.

        Yields ("delta", text) as text arrives and ("segment", {...}) when a text block is
        complete, with its citation numbers resolved, then ("answer", Answer) once. Uses
        the same request as `answer`, so cached evaluation responses replay here too.
        """
        start = time.perf_counter()
        hits, declined = self._gate(question, hits)
        if declined:
            declined.latency_ms = (time.perf_counter() - start) * 1000
            yield "answer", declined
            return
        registry = _Citations(hits)
        stats = CallStats()
        response: dict = {}
        for kind, value in get_llm().stream(**self._request(question, hits)):
            if kind == "text":
                yield "delta", value
            elif kind == "block" and value["type"] == "text":
                _, segment = registry.add(value)
                yield "segment", {"text": segment["text"], "citations": [
                    asdict(registry.by_n[c["n"]]) for c in segment["citations"]]}  # fmt: skip
            elif kind == "done":
                response, stats = value
        answer = self._parse(question, response, hits)
        answer.top_rerank, answer.llm = top_rerank(hits), stats
        answer.latency_ms = (time.perf_counter() - start) * 1000
        yield "answer", answer

    def explain_decline(
        self, question: str, answer: Answer, hits: list[Hit], coverage: str = ""
    ) -> DeclineNote:
        """Plain-language reason for a decline. Weak retrieval gets a rule-based note (the
        passages are off-topic, so there is nothing to point at); a model decline gets a
        short note from the fast model, grounded in the same passages with citations.
        `coverage` names the companies and years indexed, so it can say a company isn't
        covered rather than that it saw no passage from it."""
        if answer.abstain_reason == "weak_retrieval":
            named = find_companies(question)
            if not named:
                return DeclineNote(
                    "The question doesn't name any of the 50 companies covered "
                    "here, and nothing in their reports comes close to it."
                )
            return DeclineNote(
                f"Nothing in the {', '.join(named)} reports covered here comes "
                "close to this question."
            )
        hits = hits[: self.max_passages]
        request = self._request(question, hits)
        request.update(
            model=FAST_MODEL,
            max_tokens=2000,
            output_config={"effort": "medium"},
            system=[
                {
                    "type": "text",
                    "text": EXPLAIN_SYSTEM.format(coverage=coverage),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
        )
        response, stats = get_llm().create(**request)
        registry = _Citations(hits)
        segments, parts = [], []
        for block in response["content"]:
            if block["type"] == "text":
                text, segment = registry.add(block)
                parts.append(text)
                segment["citations"] = [asdict(registry.by_n[c["n"]]) for c in segment["citations"]]
                segments.append(segment)
        return DeclineNote("".join(parts).strip(), segments, list(registry.by_n.values()), stats)

    def _parse(self, question: str, response: dict, hits: list[Hit]) -> Answer:
        registry = _Citations(hits)
        parts: list[str] = []
        segments: list[dict] = []
        for block in response["content"]:
            if block["type"] != "text":
                continue
            text, segment = registry.add(block)
            parts.append(text)
            segments.append(segment)
        text = "".join(parts).strip()
        abstained = ABSTAIN.rstrip(".").lower() in text.lower()
        return Answer(
            question=question, text=text, abstained=abstained,
            abstain_reason="model" if abstained else None,
            citations=list(registry.by_n.values()), segments=segments,
            passages=[h.chunk_id for h in hits],
        )  # fmt: skip


def top_rerank(hits: list[Hit]) -> float | None:
    """Best cross-encoder score among the passages; None when the pipeline doesn't rerank."""
    return max((h.debug["rerank"] for h in hits if "rerank" in h.debug), default=None)


class _Citations:
    """Numbers citations in order of first use; a repeated (passage, quote) keeps its number."""

    def __init__(self, hits: list[Hit]):
        self.hits = hits
        self.keys: dict[tuple[int, str], int] = {}
        self.by_n: dict[int, Citation] = {}

    def add(self, block: dict) -> tuple[str, dict]:
        """A text block's text with [n] markers appended, and its segment record."""
        markers: list[int] = []
        cited: list[dict] = []
        for c in block.get("citations") or []:
            h = self.hits[c["document_index"]]
            key = (h.chunk_id, c["cited_text"])
            if key not in self.keys:
                n = self.keys[key] = len(self.keys) + 1
                self.by_n[n] = Citation(
                    n=n, chunk_id=h.chunk_id, ticker=h.ticker, fiscal_year=h.fiscal_year,
                    item=h.item, page=h.page_start, cited_text=c["cited_text"],
                    url=text_fragment_url(h.url, c["cited_text"]),
                )  # fmt: skip
            n = self.keys[key]
            cited.append({"n": n, "chunk_id": h.chunk_id, "cited_text": c["cited_text"]})
            if n not in markers:
                markers.append(n)
        text = block["text"] + "".join(f"[{n}]" for n in markers)
        return text, {"text": block["text"], "citations": cited}
