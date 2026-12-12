"""Query understanding: which companies and fiscal years a question is about.

Rule-based on purpose. The corpus has a closed set of 50 companies, so matching names and
years against what is actually indexed is cheap, deterministic and easy to evaluate; an LLM
rewriter can replace it later and be measured against it.

The result scopes retrieval to specific filings. With three near-identical annual reports per
company, the baseline put only about half of its top 10 in the right year's filing, so this is
where most of the recoverable recall is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

import psycopg

# Names people use that differ from EDGAR's registrant names. Keys are tickers.
ALIASES: dict[str, list[str]] = {
    "AAPL": ["apple"],
    "ABBV": ["abbvie"],
    "ADBE": ["adobe"],
    "AMD": ["amd", "advanced micro devices"],
    "AMZN": ["amazon"],
    "BA": ["boeing"],
    "BAC": ["bank of america", "bofa"],
    "BRK-B": ["berkshire hathaway", "berkshire"],
    "CAT": ["caterpillar"],
    "COST": ["costco"],
    "CRM": ["salesforce"],
    "CSCO": ["cisco"],
    "CVX": ["chevron"],
    "DE": ["deere", "john deere"],
    "DIS": ["disney", "walt disney"],
    "GE": ["ge aerospace", "general electric", "ge"],
    "GOOGL": ["alphabet", "google"],
    "GS": ["goldman sachs", "goldman"],
    "HD": ["home depot"],
    "HON": ["honeywell"],
    "IBM": ["ibm"],
    "INTC": ["intel"],
    "JNJ": ["johnson & johnson", "johnson and johnson", "j&j"],
    "JPM": ["jpmorgan chase", "jpmorgan", "jp morgan", "chase"],
    "KO": ["coca-cola", "coca cola", "coke"],
    "LLY": ["eli lilly", "lilly"],
    "LMT": ["lockheed martin", "lockheed"],
    "MA": ["mastercard"],
    "MCD": ["mcdonald's", "mcdonalds", "mcdonald’s"],
    "META": ["meta", "facebook", "meta platforms"],
    "MRK": ["merck"],
    "MS": ["morgan stanley"],
    "MSFT": ["microsoft"],
    "NFLX": ["netflix"],
    "NKE": ["nike"],
    "NVDA": ["nvidia"],
    "ORCL": ["oracle"],
    "PEP": ["pepsico", "pepsi"],
    "PFE": ["pfizer"],
    "PG": ["procter & gamble", "procter and gamble", "p&g"],
    "SBUX": ["starbucks"],
    "T": ["at&t"],
    "TSLA": ["tesla"],
    "UNH": ["unitedhealth", "unitedhealth group", "united health"],
    "UPS": ["ups", "united parcel service"],
    "V": ["visa"],
    "VZ": ["verizon"],
    "WFC": ["wells fargo"],
    "WMT": ["walmart", "wal-mart"],
    "XOM": ["exxonmobil", "exxon mobil", "exxon"],
}

YEAR_RE = re.compile(r"\b(fy\s?|fiscal\s+(?:year\s+)?)?(20\d{2})\b", re.I)
# "FY25", "FY'25", "fiscal '25": two digits only count with a fiscal marker.
SHORT_FISCAL_YEAR_RE = re.compile(r"\b(?:fy\s?'?|fiscal\s+(?:year\s+)?')(\d{2})\b", re.I)


@dataclass
class QueryScope:
    """Filings a question is about. Empty tickers means "any company"."""

    tickers: list[str] = field(default_factory=list)  # in order of mention
    years: list[int] = field(default_factory=list)  # as written in the question
    doc_ids: dict[str, list[int]] = field(default_factory=dict)  # ticker -> documents in scope
    filings: list[tuple[str, int]] = field(default_factory=list)  # (ticker, fiscal_year) in scope
    # Filings to favour without excluding the rest: the latest report when no year is given.
    preferred_doc_ids: list[int] = field(default_factory=list)
    year_defaulted: bool = False  # no usable year in the question, so the latest is preferred

    @property
    def all_doc_ids(self) -> list[int]:
        return [d for ids in self.doc_ids.values() for d in ids]

    def describe(self) -> dict:
        return {"tickers": self.tickers, "years": self.years, "filings": self.filings,
                "preferred_doc_ids": self.preferred_doc_ids,
                "latest_preferred": self.year_defaulted}  # fmt: skip


def _alias_patterns() -> list[tuple[re.Pattern, str]]:
    pats = []
    for ticker, names in ALIASES.items():
        for name in names:
            # "ge" and "ups" are only trusted in upper case, as written in a question.
            flags = 0 if name in {"ge", "ups", "amd", "ibm"} else re.I
            text = name.upper() if flags == 0 else re.escape(name)
            pats.append((re.compile(rf"(?<![\w&-]){text}(?![\w&-])", flags), ticker))
    # Longest names first so "bank of america" wins over a shorter overlapping alias.
    pats.sort(key=lambda p: -len(p[0].pattern))
    return pats


_PATTERNS = _alias_patterns()


def find_companies(question: str) -> list[str]:
    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for pat, ticker in _PATTERNS:
        for m in pat.finditer(question):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), ticker))
    seen: list[str] = []
    for _, t in sorted(found):
        if t not in seen:
            seen.append(t)
    return seen


def without_other_companies(question: str, keep: str) -> str:
    """The question with every company except `keep` removed, for a per-company sub-search.

    "Which had more employees, Alphabet or Meta?" searched in Meta's filing should not pull
    the query embedding toward the word "Alphabet".
    """
    out = question
    for pat, ticker in _PATTERNS:
        if ticker != keep:
            out = pat.sub(" ", out)
    return re.sub(r"\s+", " ", out).strip()


def find_years(question: str) -> list[tuple[int, bool]]:
    """Years in the question, each flagged True when written as a fiscal year ("FY2025")."""
    found = [(m.start(), int(m[2]), bool(m[1])) for m in YEAR_RE.finditer(question)]
    found += [(m.start(), 2000 + int(m[1]), True) for m in SHORT_FISCAL_YEAR_RE.finditer(question)]
    years: list[tuple[int, bool]] = []
    for _, year, fiscal in sorted(found):
        if (year, fiscal) not in years:
            years.append((year, fiscal))
    return years


class ScopeResolver:
    """Maps a question to document ids, using the filings actually in the index."""

    def __init__(self, conn: psycopg.Connection, soft_years: bool = False):
        # soft_years: a year in the question only prefers its filings instead of
        # excluding the others (the control for the LLM resolver's soft filtering).
        self.soft_years = soft_years
        rows = conn.execute("SELECT ticker, fiscal_year, id, report_date FROM documents").fetchall()
        self.filings: dict[str, dict[int, int]] = {}
        self.period_end: dict[tuple[str, int], date] = {}
        for ticker, year, doc_id, report_date in rows:
            self.filings.setdefault(ticker, {})[year] = doc_id
            self.period_end[(ticker, year)] = report_date

    def _fiscal_years_for(self, ticker: str, year: int, is_fiscal: bool) -> list[int]:
        """Fiscal years a year in the question can refer to.

        "Fiscal 2025" is the company's own label. A bare "2025" is a calendar year, which
        for a company whose fiscal year ends mid-year (Microsoft: June; NVIDIA: January)
        overlaps two annual reports: the one ending in 2025 and the one ending in 2026.
        """
        available = self.filings[ticker]
        if is_fiscal:
            return [year] if year in available else []
        out = []
        for fy in sorted(available):
            end = self.period_end[(ticker, fy)]
            if end.year == year or (end.year == year + 1 and end.month < 12):
                out.append(fy)
        return out

    def resolve(self, question: str, prefer_latest: bool = True) -> QueryScope:
        tickers = [t for t in find_companies(question) if t in self.filings]
        mentions = find_years(question)
        scope = QueryScope(tickers=tickers, years=[y for y, _ in mentions])
        for t in tickers:
            available = self.filings[t]
            wanted = sorted(
                {fy for y, fiscal in mentions for fy in self._fiscal_years_for(t, y, fiscal)}
            )
            if not wanted:
                # "How many employees does Cisco have?" most likely means the current report,
                # but a fact can appear only in an older one, so every filing stays searchable
                # and the latest is only preferred (see RetrievalPipeline._candidates).
                wanted = sorted(available)
                if prefer_latest:
                    scope.preferred_doc_ids.append(available[max(available)])
                    scope.year_defaulted = True
            elif self.soft_years:
                scope.preferred_doc_ids.extend(available[y] for y in wanted)
                wanted = sorted(available)
            scope.doc_ids[t] = [available[y] for y in wanted]
            scope.filings.extend((t, y) for y in wanted)
        return scope
