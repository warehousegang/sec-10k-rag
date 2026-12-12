"""Download -> parse -> chunk -> embed -> store, incrementally.

Re-running is cheap: downloads are cached on disk, and a (filing, chunker) pair is only
re-chunked and re-embedded when the filing's bytes, the parser version, the chunker's
settings or the embedding model change (tracked in ``index_state.config_hash``).
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import psycopg

from tenk.config import get_settings
from tenk.db import ensure_partition
from tenk.embed import embed_passages
from tenk.ingest.chunk import CHUNKERS, DocContext, dedupe
from tenk.ingest.edgar import EdgarClient
from tenk.ingest.parse import PARSER_VERSION, parse_10k

log = logging.getLogger(__name__)


def read_companies(path: Path) -> list[str]:
    with path.open() as f:
        return [row["ticker"].strip().upper() for row in csv.DictReader(f)]


def download_all(tickers: list[str], years: int) -> list[Path]:
    client = EdgarClient()
    ticker_map = client.ticker_map()
    paths = []
    for ticker in tickers:
        if ticker not in ticker_map:
            log.warning("ticker %s not found on EDGAR, skipping", ticker)
            continue
        cik, name = ticker_map[ticker]
        for filing in client.annual_reports(ticker, cik, name, limit=years):
            path = client.download(filing)
            log.info("%s FY%s %s", ticker, filing.fiscal_year, filing.accession)
            paths.append(path)
    return paths


def local_filings(data_dir: Path | None = None) -> list[Path]:
    root = (data_dir or get_settings().data_dir) / "edgar" / "filings"
    return sorted(root.glob("*/*/primary.htm"))


@dataclass
class IndexStats:
    filings: int = 0
    skipped: int = 0
    chunks: int = 0
    duplicates_dropped: int = 0


def _upsert_document(conn: psycopg.Connection, meta: dict, n_pages: int, sha: str) -> int:
    row = conn.execute(
        """
        INSERT INTO documents (accession, cik, ticker, company, form, fiscal_year, report_date,
                               filing_date, url, n_pages, raw_sha256, parser_version)
        VALUES (%(accession)s, %(cik)s, %(ticker)s, %(company)s, %(form)s, %(fiscal_year)s,
                %(report_date)s, %(filing_date)s, %(url)s, %(n_pages)s, %(sha)s, %(pv)s)
        ON CONFLICT (accession) DO UPDATE SET
            n_pages = EXCLUDED.n_pages, raw_sha256 = EXCLUDED.raw_sha256,
            parser_version = EXCLUDED.parser_version, indexed_at = now()
        RETURNING id
        """,
        meta | {"n_pages": n_pages, "sha": sha, "pv": PARSER_VERSION},
    ).fetchone()
    return row[0]


def _config_hash(chunker: str, sha: str) -> str:
    settings = get_settings()
    key = f"{chunker}|{sha}|{PARSER_VERSION}|{settings.embedding_model}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def index_filings(conn: psycopg.Connection, paths: list[Path], chunkers: list[str]) -> IndexStats:
    stats = IndexStats()
    for name in chunkers:
        ensure_partition(conn, name)

    for path in paths:
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        meta = json.loads((path.parent / "filing.json").read_text())

        existing = conn.execute(
            """SELECT s.chunker, s.config_hash FROM index_state s
               JOIN documents d ON d.id = s.doc_id WHERE d.accession = %s""",
            (meta["accession"],),
        ).fetchall()
        done = {c: h for c, h in existing}
        todo = [c for c in chunkers if done.get(c) != _config_hash(c, sha)]
        if not todo:
            stats.skipped += 1
            continue

        parsed = parse_10k(raw)
        doc_id = _upsert_document(conn, meta, parsed.n_pages, sha)
        ctx = DocContext(meta["company"], meta["ticker"], meta["fiscal_year"])

        for name in todo:
            raw_chunks = CHUNKERS[name](parsed, ctx)
            chunks = dedupe(raw_chunks)
            stats.duplicates_dropped += len(raw_chunks) - len(chunks)
            vectors = embed_passages([c.embed_text for c in chunks])

            conn.execute("DELETE FROM chunks WHERE chunker = %s AND doc_id = %s", (name, doc_id))
            with conn.cursor().copy(
                "COPY chunks (chunker, doc_id, idx, kind, item, heading, page_start, page_end, "
                "text, embed_text, content_hash, n_words, embedding) FROM STDIN"
            ) as copy:
                for c, v in zip(chunks, vectors, strict=True):
                    copy.write_row((
                        name, doc_id, c.idx, c.kind, c.item, c.heading, c.page_start,
                        c.page_end, c.text, c.embed_text, c.content_hash, c.n_words,
                        "[" + ",".join(f"{x:.6f}" for x in v) + "]",
                    ))  # fmt: skip
            conn.execute(
                """INSERT INTO index_state (doc_id, chunker, config_hash, n_chunks)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (doc_id, chunker) DO UPDATE
                   SET config_hash = EXCLUDED.config_hash, n_chunks = EXCLUDED.n_chunks""",
                (doc_id, name, _config_hash(name, sha), len(chunks)),
            )
            conn.commit()
            stats.chunks += len(chunks)
            log.info("%s FY%s [%s] %d chunks", ctx.ticker, ctx.fiscal_year, name, len(chunks))
        stats.filings += 1
    return stats
