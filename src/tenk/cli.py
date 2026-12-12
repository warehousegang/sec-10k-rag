"""Command-line entry points: `tenk download`, `tenk index`, `tenk search`, `tenk eval`."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import typer

from tenk.config import get_settings

app = typer.Typer(add_completion=False, help="RAG over SEC 10-K filings.")
DEFAULT_CHUNKERS = ["fixed", "structured"]


@app.callback()
def _setup(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


@app.command()
def download(
    companies: Path = typer.Option(Path("companies.csv")),
    years: int = typer.Option(3, help="Most recent N annual reports per company."),
) -> None:
    """Download 10-K filings from SEC EDGAR (cached; safe to re-run)."""
    from tenk.ingest.pipeline import download_all, read_companies

    paths = download_all(read_companies(companies), years)
    typer.echo(f"{len(paths)} filings on disk under {get_settings().data_dir / 'edgar'}")


@app.command()
def index(
    chunker: list[str] = typer.Option(DEFAULT_CHUNKERS, help="Chunking strategies to index."),
    limit: int = typer.Option(0, help="Only index the first N filings (0 = all)."),
) -> None:
    """Parse, chunk, embed and store every downloaded filing that changed."""
    from tenk.db import connect, init_schema
    from tenk.ingest.pipeline import index_filings, local_filings

    paths = local_filings()
    if limit:
        paths = paths[:limit]
    with connect() as conn:
        init_schema(conn)
        stats = index_filings(conn, paths, chunker)
    typer.echo(json.dumps(stats.__dict__))


@app.command()
def search(query: str, chunker: str = "structured", variant: str = "", k: int = 5) -> None:
    """Run a retrieval pipeline for one query and print the hits with their stage scores."""
    from tenk.db import connect
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    with connect() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant or DEFAULT_VARIANT](chunker))
        hits = pipeline.search(query, k)
        typer.echo(f"{pipeline.name}  scope={pipeline.last_trace.scope}")
        for h in hits:
            typer.echo(f"{h.score:.3f}  {h.ticker} FY{h.fiscal_year} Item {h.item} p.{h.page_start}"
                       f"  {h.heading[:60]}  {h.debug}")  # fmt: skip
            typer.echo("      " + h.text[:200].replace("\n", " ") + "\n")


@app.command("eval")
def run_evaluation(
    golden: Path = typer.Option(Path("eval/golden.yaml")),
    variant: list[str] = typer.Option(["dense"], help="Pipeline presets, see VARIANTS."),
    chunker: list[str] = typer.Option(DEFAULT_CHUNKERS),
    out: Path = typer.Option(Path("eval/results")),
    table: str = typer.Option("baseline", help="Name of the results table to write."),
    readme: Path | None = typer.Option(None, help="Also update this table in this file."),
) -> None:
    """Score each variant x chunker on the golden set; writes eval/results/ and a table.

    The README holds each table between <!-- results:NAME --> markers (and NAME-by-type).
    """
    from tenk.db import connect
    from tenk.eval.golden import load_golden
    from tenk.eval.run import markdown_by_type, markdown_table, run_eval
    from tenk.retrieval.pipeline import VARIANTS, RetrievalPipeline

    unknown = set(variant) - VARIANTS.keys()
    if unknown:
        raise typer.BadParameter(f"unknown variant(s) {unknown}; choose from {list(VARIANTS)}")
    questions = load_golden(golden)
    summaries = []
    with connect() as conn:
        for v in variant:
            for c in chunker:
                pipeline = RetrievalPipeline(conn, VARIANTS[v](c))
                summaries.append(run_eval(pipeline, questions, out))
                typer.echo(f"{pipeline.name}: recall@10 {summaries[-1]['overall']['recall@10']}")
    overall, by_type = markdown_table(summaries), markdown_by_type(summaries)
    (out / f"{table}.md").write_text(f"{overall}\n\n{by_type}\n")
    typer.echo(f"{overall}\n\n{by_type}")
    if readme:
        text = readme.read_text()
        for name, body in ((table, overall), (f"{table}-by-type", by_type)):
            text = re.sub(
                rf"(<!-- results:{name} -->\n).*?(\n<!-- /results:{name} -->)",
                lambda m, t=body: m[1] + t + m[2],
                text,
                flags=re.S,
            )
        readme.write_text(text)


@app.command("check-golden")
def check_golden(golden: Path = typer.Option(Path("eval/golden.yaml"))) -> None:
    """Verify every evidence quote can be found in its filing (catches typos and wrong years)."""
    from tenk.eval.golden import load_golden, quote_coverage
    from tenk.ingest.parse import parse_10k
    from tenk.ingest.pipeline import local_filings

    by_filing = {}
    for path in local_filings():
        meta = json.loads((path.parent / "filing.json").read_text())
        by_filing[(meta["ticker"], meta["fiscal_year"])] = (path, meta)

    texts: dict[tuple[str, int], str] = {}
    problems = 0
    for q in load_golden(golden):
        for ev in q.evidence:
            key = (ev.ticker, ev.fiscal_year)
            if key not in by_filing:
                typer.echo(f"{q.id}: no filing for {key}")
                problems += 1
                continue
            if key not in texts:
                path, meta = by_filing[key]
                exhibits = [(path.parent / n).read_bytes() for n in meta.get("exhibits", [])]
                parsed = parse_10k(path.read_bytes(), exhibits)
                texts[key] = "\n".join(b.text for b in parsed.blocks)
            coverage = quote_coverage(ev.quote, texts[key])
            if coverage < 1.0:
                typer.echo(f"{q.id}: quote only {coverage:.0%} found in {key}")
                problems += 1
    typer.echo(f"{problems} problem(s)")
    raise typer.Exit(1 if problems else 0)


@app.command()
def stats() -> None:
    """Corpus statistics."""
    from tenk.db import connect

    with connect() as conn:
        docs = conn.execute(
            "SELECT count(*), count(DISTINCT ticker), sum(n_pages) FROM documents"
        ).fetchone()
        typer.echo(f"filings={docs[0]} companies={docs[1]} pages={docs[2]}")
        for row in conn.execute(
            "SELECT chunker, kind, count(*), round(avg(n_words)) "
            "FROM chunks GROUP BY 1, 2 ORDER BY 1, 2"
        ):
            typer.echo(f"  {row[0]:<11} {row[1]:<6} chunks={row[2]:>7} avg_words={row[3]}")


if __name__ == "__main__":
    app()
