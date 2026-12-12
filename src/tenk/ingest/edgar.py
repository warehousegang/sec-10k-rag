"""A small, polite client for SEC EDGAR.

EDGAR's fair-access policy asks for (a) a User-Agent naming the requester and a contact
address and (b) no more than 10 requests per second. Both are enforced here, and every
response is cached on disk so re-running ingestion never re-downloads a filing.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import httpx

from tenk.config import get_settings

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession_nodash}/{document}"
INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession_nodash}/{accession}-index.htm"
# Some filers (IBM, Wells Fargo) put MD&A and the financial statements in Exhibit 13, the
# annual report to shareholders, and incorporate it into the 10-K by reference.
INDEX_ROW_RE = re.compile(r"<tr.*?</tr>", re.S | re.I)
INDEX_CELL_RE = re.compile(r"<td.*?</td>", re.S | re.I)
INDEX_HREF_RE = re.compile(r'href="(?:/ix\?doc=)?(/Archives/[^"]+)"', re.I)
TAG_RE = re.compile(r"<[^>]+>")
# The inline-XBRL cover page tags the fiscal year the company itself uses. It differs from
# the calendar year of the period end for January/February year-ends: Home Depot's year
# ending 2026-02-01 is its "fiscal 2025", while NVIDIA's ending 2026-01-25 is "fiscal 2026".
FISCAL_YEAR_FOCUS_RE = re.compile(
    rb'name="dei:DocumentFiscalYearFocus"[^>]*>\s*(?:<[^>]+>\s*)*(\d{4})'
)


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
    fiscal_year_focus: int | None = None  # as tagged on the XBRL cover page, once downloaded
    fiscal_year_offset: int = 0  # company's label minus the calendar year of the period end
    exhibits: tuple[str, ...] = ()  # local file names of Exhibit 13 documents

    @property
    def fiscal_year(self) -> int:
        # Name the year for the calendar year it ends in (Apple's FY2025 ends Sep 2025),
        # shifted by the company's own convention: see `fiscal_year_offsets`.
        return int(self.report_date[:4]) + self.fiscal_year_offset

    @property
    def url(self) -> str:
        return ARCHIVE_URL.format(
            cik=self.cik,
            accession_nodash=self.accession.replace("-", ""),
            document=self.primary_document,
        )

    @property
    def index_url(self) -> str:
        return INDEX_URL.format(
            cik=self.cik, accession_nodash=self.accession.replace("-", ""), accession=self.accession
        )

    def to_dict(self) -> dict:
        return asdict(self) | {"fiscal_year": self.fiscal_year, "url": self.url}


def fiscal_year_offsets(filings: list[Filing]) -> int:
    """A company's fiscal-year naming convention, as an offset from the period-end year.

    Companies with January/February year-ends disagree: Home Depot calls the year ending
    2026-02-01 "fiscal 2025" (offset -1) while NVIDIA calls the year ending 2026-01-25
    "fiscal 2026" (offset 0). The XBRL cover tag says which, but it is hand-entered and
    sometimes wrong (Salesforce tagged both its FY2025 and FY2026 reports "2025"), so we
    take the most common offset across the company's filings rather than trusting each one.
    """
    offsets = [f.fiscal_year_focus - int(f.report_date[:4]) for f in filings if f.fiscal_year_focus]
    offsets = [o for o in offsets if o in (-1, 0)]
    return max(set(offsets), key=offsets.count) if offsets else 0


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

    def _submission_pages(self, cik: int):
        """Yield the filing-index columns for a company, newest first.

        ``submissions/CIK##########.json`` holds only the most recent ~1,000 filings. Banks
        file thousands of prospectus supplements a year, so their older 10-Ks live in the
        paginated ``files`` listed alongside it, which we only fetch when needed.
        """
        url = SUBMISSIONS_URL.format(cik=cik)
        data = json.loads(self._cached(url, self.cache_dir / "submissions" / f"{cik}.json"))
        yield data.get("name"), data["filings"]["recent"]
        for page in data["filings"].get("files", []):
            name = page["name"]
            url = SUBMISSIONS_PAGE_URL.format(name=name)
            yield None, json.loads(self._cached(url, self.cache_dir / "submissions" / name))

    def annual_reports(self, ticker: str, cik: int, company: str, limit: int) -> list[Filing]:
        """The `limit` most recent original 10-K filings (amendments are skipped)."""
        filings: list[Filing] = []
        for name, cols in self._submission_pages(cik):
            company = name or company
            for i, form in enumerate(cols["form"]):
                if form != "10-K":
                    continue
                filings.append(
                    Filing(
                        ticker=ticker,
                        cik=cik,
                        company=company,
                        form=form,
                        accession=cols["accessionNumber"][i],
                        filing_date=cols["filingDate"][i],
                        report_date=cols["reportDate"][i],
                        primary_document=cols["primaryDocument"][i],
                    )
                )
            if len(filings) >= limit:
                break
        filings.sort(key=lambda f: f.report_date, reverse=True)
        return filings[:limit]

    def exhibit_13_urls(self, filing: Filing) -> list[str]:
        """URLs of any Exhibit 13 documents listed in the filing's index page."""
        folder = self.cache_dir / "filings" / filing.ticker / filing.accession
        page = self._cached(filing.index_url, folder / "index.htm").decode("utf-8", "replace")
        urls = []
        for row in INDEX_ROW_RE.findall(page):
            cells = [TAG_RE.sub("", c).strip() for c in INDEX_CELL_RE.findall(row)]
            href = INDEX_HREF_RE.search(row)
            is_ex13 = len(cells) >= 4 and cells[3].upper().startswith("EX-13")
            if is_ex13 and href and href[1].lower().endswith((".htm", ".html")):
                urls.append("https://www.sec.gov" + href[1])
        return urls

    def download(self, filing: Filing) -> tuple[Path, Filing]:
        """Fetch the filing's primary document and any Exhibit 13 (all cached).

        Returns the primary document's path and the filing with its XBRL fiscal-year tag and
        exhibit file names filled in. Metadata is written separately by `write_metadata`,
        once the company's fiscal-year convention is known.
        """
        folder = self.cache_dir / "filings" / filing.ticker / filing.accession
        html_path = folder / "primary.htm"
        raw = self._cached(filing.url, html_path)
        exhibits = []
        for n, url in enumerate(self.exhibit_13_urls(filing), start=1):
            name = f"ex13_{n}.htm"
            self._cached(url, folder / name)
            exhibits.append(name)
        m = FISCAL_YEAR_FOCUS_RE.search(raw)
        filing = replace(
            filing, fiscal_year_focus=int(m[1]) if m else None, exhibits=tuple(exhibits)
        )
        return html_path, filing

    def write_metadata(self, filing: Filing) -> None:
        folder = self.cache_dir / "filings" / filing.ticker / filing.accession
        (folder / "filing.json").write_text(json.dumps(filing.to_dict(), indent=2))
