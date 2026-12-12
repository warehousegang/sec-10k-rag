"""Query scope decided by Claude instead of by rules.

The rule-based resolver (query.py) turns every year in a question into a hard filter. On
the dev sets that was the largest single gain; on held-out questions it cost recall,
because "2023" in a question does not always mean "the FY2023 report": a fact about 2023 can
be stated (or only stated) in the following year's report, a year can be part of a phrase
("from 2024 through 2026"), and a question with no year at all may still be about one
specific year.

Here Haiku reads the question next to the list of filings actually indexed and decides
three things: which companies it is about, which fiscal years' reports most likely hold the
answer, and how sure it is. Only a "certain" year becomes a hard filter; otherwise every
filing of the company stays searchable and the chosen reports are only preferred, the same
soft mechanism the rule resolver uses for questions with no year.
"""

from __future__ import annotations

import psycopg

from tenk.llm import FAST_MODEL, CallStats, get_llm
from tenk.retrieval.query import QueryScope, ScopeResolver

SYSTEM = """\
You route questions about SEC Form 10-K annual reports to the reports most likely to answer
them. The index holds the reports listed below and nothing else.

{catalog}

Return JSON:
- companies: tickers of the companies the question asks about, in order of mention. Empty if
  it names no company in the list (then the whole index is searched).
- fiscal_years: for those companies, the fiscal years (FY labels as listed) of the reports
  most likely to contain the answer. Use the company's own fiscal calendar: a fiscal year is
  labelled by the calendar year in which it ends (e.g. a year ending June 30, 2025 is FY2025),
  and a bare calendar year in the question may fall in a fiscal year with a different label.
  A 10-K reports the latest year plus comparisons with one or two prior years.
  Leave empty when the question gives no indication of a time period.
- year_certainty: "certain" only when the question explicitly pins the period and the answer
  must be in those reports; "likely" when the period is implied or the answer could also be
  in a neighbouring year's report; "none" when there is no time indication (then the most
  recent report is preferred).
Do not answer the question."""

SCHEMA = {
    "type": "object",
    "properties": {
        "companies": {"type": "array", "items": {"type": "string"}},
        "fiscal_years": {"type": "array", "items": {"type": "integer"}},
        "year_certainty": {"type": "string", "enum": ["certain", "likely", "none"]},
    },
    "required": ["companies", "fiscal_years", "year_certainty"],
    "additionalProperties": False,
}


class LLMScopeResolver(ScopeResolver):
    """Same output as ScopeResolver (a QueryScope), decided by Claude."""

    def __init__(self, conn: psycopg.Connection):
        super().__init__(conn)
        names = dict(conn.execute("SELECT DISTINCT ticker, company FROM documents").fetchall())
        lines = []
        for ticker in sorted(self.filings):
            reports = ", ".join(
                f"FY{fy} (ended {self.period_end[(ticker, fy)].isoformat()})"
                for fy in sorted(self.filings[ticker])
            )
            lines.append(f"{ticker} | {names[ticker]} | {reports}")
        self.system = SYSTEM.format(catalog="ticker | registrant | reports\n" + "\n".join(lines))
        self.last_stats = CallStats()
        self.last_decision: dict = {}

    def resolve(self, question: str, prefer_latest: bool = True) -> QueryScope:
        decision, self.last_stats = get_llm().json(
            model=FAST_MODEL, system=self.system, user=question, schema=SCHEMA, max_tokens=1024
        )
        self.last_decision = decision
        tickers = [t for t in dict.fromkeys(decision["companies"]) if t in self.filings]
        years = sorted(set(decision["fiscal_years"]))
        certain = decision["year_certainty"] == "certain"
        scope = QueryScope(tickers=tickers, years=years)
        for t in tickers:
            available = self.filings[t]
            chosen = [y for y in years if y in available]
            if chosen and certain:
                wanted = chosen
            else:
                wanted = sorted(available)
                preferred = chosen or ([max(available)] if prefer_latest else [])
                scope.preferred_doc_ids.extend(available[y] for y in preferred)
                scope.year_defaulted = not chosen
            scope.doc_ids[t] = [available[y] for y in wanted]
            scope.filings.extend((t, y) for y in wanted)
        return scope
