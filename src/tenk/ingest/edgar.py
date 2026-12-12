"""A small, polite client for SEC EDGAR.

EDGAR's fair-access policy asks for (a) a User-Agent naming the requester and a contact
address and (b) no more than 10 requests per second. Both are enforced here, and every
response is cached on disk so re-running ingestion never re-downloads a filing.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from tenk.config import get_settings

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession_nodash}/{document}"


@dataclass(frozen=True)
class Filing:
    """One 10-K filing's identity and where its primary document lives."""

    ticker: str
    cik: int
    company: str
    form: str
    accession: str
    filing_date: str
    report_date: str  # period of report, i.e. fiscal year end
    primary_document: str

    @property
    def fiscal_year(self) -> int:
        # A fiscal year is named for the calendar year it ends in (Apple's FY2025 ends Sep 2025).
        return int(self.report_date[:4])

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(
            cik=self.cik,
            accession_nodash=self.accession.replace("-", ""),
            document=self.primary_document,
        )

    def to_dict(self) -> dict:
        return asdict(self) | {"fiscal_year": self.fiscal_year, "url": self.url}


class RateLimiter:
    """Spaces calls at least 1/max_rps seconds apart, across threads."""

    def __init__(self, max_rps: float):
        self._interval = 1.0 / max_rps
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self._interval
        if delay > 0:
            time.sleep(delay)


class EdgarClient:
    def __init__(self, cache_dir: Path | None = None):
        settings = get_settings()
        if not settings.sec_user_agent.strip():
            raise RuntimeError(
                "SEC_USER_AGENT is not set. EDGAR requires a User-Agent with a contact address, "
                "e.g. SEC_USER_AGENT='my-app you@example.com'."
            )
        self._http = httpx.Client(
            headers={"User-Agent": settings.sec_user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=60.0,
            follow_redirects=True,
        )
        self._limiter = RateLimiter(settings.sec_max_rps)
        self.cache_dir = cache_dir or settings.data_dir / "edgar"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get(self, url: str, attempts: int = 4) -> bytes:
        for attempt in range(attempts):
            self._limiter.wait()
            response = self._http.get(url)
            if response.status_code == 200:
                return response.content
            if response.status_code in (429, 500, 502, 503) and attempt < attempts - 1:
                time.sleep(2**attempt * 2)  # back off: EDGAR throttles bursts with 429s
                continue
            response.raise_for_status()
        raise RuntimeError(f"unreachable: {url}")

    def _cached(self, url: str, path: Path) -> bytes:
        if path.exists():
            return path.read_bytes()
        content = self._get(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return content

    def ticker_map(self) -> dict[str, tuple[int, str]]:
        """Ticker -> (CIK, company name)."""
        raw = json.loads(self._cached(TICKERS_URL, self.cache_dir / "company_tickers.json"))
        return {row["ticker"].upper(): (int(row["cik_str"]), row["title"]) for row in raw.values()}

    def annual_reports(self, ticker: str, cik: int, company: str, limit: int) -> list[Filing]:
        """The `limit` most recent original 10-K filings (amendments are skipped)."""
        url = SUBMISSIONS_URL.format(cik=cik)
        data = json.loads(self._cached(url, self.cache_dir / "submissions" / f"{cik}.json"))
        recent = data["filings"]["recent"]
        filings = []
        for i, form in enumerate(recent["form"]):
            if form != "10-K":
                continue
            filings.append(
                Filing(
                    ticker=ticker,
                    cik=cik,
                    company=data.get("name") or company,
                    form=form,
                    accession=recent["accessionNumber"][i],
                    filing_date=recent["filingDate"][i],
                    report_date=recent["reportDate"][i],
                    primary_document=recent["primaryDocument"][i],
                )
            )
        filings.sort(key=lambda f: f.report_date, reverse=True)
        return filings[:limit]

    def download(self, filing: Filing) -> Path:
        """Fetch the filing's primary HTML document (cached) and write its metadata beside it."""
        folder = self.cache_dir / "filings" / filing.ticker / filing.accession
        html_path = folder / "primary.htm"
        self._cached(filing.url, html_path)
        (folder / "filing.json").write_text(json.dumps(filing.to_dict(), indent=2))
        return html_path
