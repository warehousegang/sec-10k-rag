"""Command-line entry points: `tenk download`, `tenk index`, `tenk search`, `tenk eval`,
`tenk bootstrap` (restore a prebuilt index) and more; `tenk --help` lists them."""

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


@app.command()
def compare(
    base: Path,
    others: list[Path],
    metric: list[str] = typer.Option(["recall@10", "mrr"]),
) -> None:
    """Paired bootstrap of each run in OTHERS against BASE (eval/results/*.questions.jsonl)."""
    from tenk.eval.compare import load_scores, paired_bootstrap

    for m in metric:
        a = load_scores(base, m)
        typer.echo(f"{m}: base {base.stem} = {sum(a.values()) / len(a):.3f} (n={len(a)})")
        for other in others:
            mean, lo, hi = paired_bootstrap(a, load_scores(other, m))
            typer.echo(f"  {other.stem}: {mean:+.3f} [{lo:+.3f}, {hi:+.3f}]")


@app.command()
def ask(question: str, variant: str = "", chunker: str = "structured", k: int = 8) -> None:
    """Answer one question with citations (needs TENK_ANTHROPIC_API_KEY)."""
    from tenk.answer import Answerer
    from tenk.db import connect
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    with connect() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant or DEFAULT_VARIANT](chunker))
        hits = pipeline.search(question, k)
    a = Answerer().answer(question, hits)
    typer.echo(a.text + "\n")
    for c in a.citations:
        typer.echo(f"[{c.n}] {c.ticker} FY{c.fiscal_year} Item {c.item} p.{c.page}: "
                   f"\"{c.cited_text[:120]}\"\n    {c.url}")  # fmt: skip
    cost = a.llm.cost_usd + pipeline.last_trace.llm.cost_usd
    typer.echo(f"\nabstained={a.abstained} ({a.abstain_reason})  top_rerank={a.top_rerank}"
               f"  cost=${cost:.4f}  {a.latency_ms:.0f} ms")  # fmt: skip


@app.command("answer-eval")
def answer_eval(
    golden: list[Path] = typer.Option([Path("eval/golden.yaml")]),
    variant: str = typer.Option("", help="Retrieval preset; default is DEFAULT_VARIANT."),
    chunker: str = "structured",
    min_rerank: float | None = typer.Option(None, help="Override the abstention threshold."),
    no_gate: bool = typer.Option(False, help="Disable the retrieval-score abstention gate."),
    k: int = typer.Option(8, help="Passages given to the answering model."),
    name: str = typer.Option("", help="Results file name (default: derived from settings)."),
    out: Path = typer.Option(Path("eval/results/answers")),
    workers: int = 6,
) -> None:
    """Answer every golden question and grade the answers (see tenk/eval/answers.py)."""
    from concurrent.futures import ThreadPoolExecutor

    from tenk.answer import DEFAULT_MIN_RERANK, Answerer
    from tenk.db import connect
    from tenk.eval.answers import score_answer, summarize_answers, write_results
    from tenk.eval.golden import load_golden
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    threshold = None if no_gate else (DEFAULT_MIN_RERANK if min_rerank is None else min_rerank)
    answerer = Answerer(min_rerank=threshold)
    for path in golden:
        questions = load_golden(path)
        retrieved = []
        with connect() as conn:
            pipeline = RetrievalPipeline(conn, VARIANTS[variant or DEFAULT_VARIANT](chunker))
            for q in questions:
                retrieved.append((pipeline.search(q.question, k), pipeline.last_trace.llm))

        def run(item):
            q, (hits, scope_cost) = item
            a = answerer.answer(q.question, hits)
            a.llm.add(scope_cost)
            return score_answer(q, a, {h.chunk_id: h for h in hits})

        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(run, zip(questions, retrieved, strict=True)))
        summary = {"retriever": pipeline.name, "min_rerank": threshold, "k": k,
                   **summarize_answers(results)}  # fmt: skip
        slug = name or f"{variant or DEFAULT_VARIANT}_gate{threshold}".replace("+", "_")
        write_results(results, summary, out / path.stem, slug)
        typer.echo(f"{path.stem}: " + json.dumps({k: v for k, v in summary.items()
                                                    if k != "by_type"}))  # fmt: skip


@app.command("decline-eval")
def decline_eval(
    results: Path = typer.Option(Path("eval/results/answers")),
    out: Path = typer.Option(Path("eval/results/answers/declines")),
) -> None:
    """Write and grade the explanation note for every question the system declined."""
    from dataclasses import asdict

    from tenk.answer import Answerer, coverage_note
    from tenk.db import connect
    from tenk.eval.declines import grade_note
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    declined = []
    for path in sorted(results.glob("*/*.answers.jsonl")):
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if r["answer"]["abstained"]:
                declined.append((path.parent.name, r))
    answerer, rows, cost = Answerer(), [], 0.0
    with connect() as conn:
        coverage = coverage_note(conn)
        pipeline = RetrievalPipeline(conn, VARIANTS[DEFAULT_VARIANT]("structured"))
        for qset, r in declined:
            hits = pipeline.search(r["question"], 30)[: answerer.max_passages]
            answer = answerer.answer(r["question"], hits)  # cached; the decision is unchanged
            note = answerer.explain_decline(r["question"], answer, hits, coverage)
            grade, stats = grade_note(r["question"], note, hits) if note.segments else ({}, None)
            cost += note.llm.cost_usd + (stats.cost_usd if stats else 0)
            rows.append({"set": qset, "id": r["id"], "question": r["question"],
                         "answerable": r["answerable"], "still_declined": answer.abstained,
                         "note": note.text, "citations": [asdict(c) for c in note.citations],
                         "grade": grade})  # fmt: skip
    graded = [x for x in rows if x["grade"]]

    def share(key: str, rs: list[dict]) -> str:
        return f"{sum(x['grade'][key] for x in rs)}/{len(rs)}"

    unans = [x for x in graded if not x["answerable"]]
    summary = {
        "declined": len(rows),
        "still_declined": sum(x["still_declined"] for x in rows),
        "graded_notes": len(graded),
        "grounded": share("grounded", graded),
        "no_answer": share("no_answer", graded),
        "plain": share("plain", graded),
        "unanswerable_grounded": share("grounded", unans),
        "with_citation": sum(bool(x["citations"]) for x in rows),
        "cost_usd": round(cost, 4),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "notes.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    typer.echo(json.dumps(summary))


@app.command("abstain-sweep")
def abstain_sweep(
    golden: list[Path] = typer.Option([Path("eval/golden.yaml")]),
    variant: str = "",
    chunker: str = "structured",
) -> None:
    """Top reranker score of answerable vs unanswerable questions, per threshold (no LLM)."""
    from tenk.db import connect
    from tenk.eval.golden import load_golden
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    rows = []
    with connect() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[variant or DEFAULT_VARIANT](chunker))
        for path in golden:
            for q in load_golden(path):
                hits = pipeline.search(q.question, 8)
                rows.append((q.answerable, max(h.debug.get("rerank", -99) for h in hits)))
    ans = sorted(s for a, s in rows if a)
    una = sorted(s for a, s in rows if not a)
    typer.echo(f"answerable n={len(ans)}  unanswerable n={len(una)}")
    typer.echo("threshold  abstain(unanswerable)  abstain(answerable)")
    for t in [x / 2 for x in range(-12, 9)]:
        typer.echo(f"{t:>9.1f}  {sum(s < t for s in una) / max(len(una), 1):>21.2f}"
                   f"  {sum(s < t for s in ans) / max(len(ans), 1):>19.2f}")  # fmt: skip
    typer.echo("unanswerable scores: " + ", ".join(f"{s:.2f}" for s in una))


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


@app.command()
def snapshot(out: Path = typer.Option(Path("snapshot")), chunker: str = "structured") -> None:
    """Write the index (database dump, BM25, LLM cache) as files for `tenk bootstrap`."""
    from tenk.snapshot import make_snapshot

    typer.echo(json.dumps(make_snapshot(out, chunker), indent=2))


@app.command()
def bootstrap(
    url: str = typer.Option("", help="Snapshot base URL (default: SNAPSHOT_URL)."),
) -> None:
    """Restore a prebuilt index into an empty database. A no-op when already indexed."""
    from tenk.snapshot import bootstrap as run

    url = url or get_settings().snapshot_url
    if not url:
        typer.echo("no snapshot URL set; skipping (index with `tenk download` + `tenk index`)")
        return
    restored = run(url)
    typer.echo(f"restored: {', '.join(restored)}" if restored else "index already present")


# Example groups shown in the demo, keyed by how a visitor would think of the question.
EXAMPLE_GROUPS = {
    "fact": ("Look up a fact", "One company, one figure or event"),
    "compare": ("Compare companies", "Two companies, same metric"),
    "change": ("Change over time", "One company across fiscal years"),
    "decline": ("Should decline", "Not in the filings: watch it say so"),
}


def _example_group(qtype: str, question: str) -> str:
    if qtype == "unanswerable":
        return "decline"
    if qtype == "comparison":
        return "compare"
    if qtype == "multi_hop" or re.search(r"\b(change|grow|grew|from .* to)\b", question, re.I):
        return "change"
    return "fact"


@app.command()
def examples(
    results: Path = typer.Option(Path("eval/results/answers")),
    out: Path = typer.Option(Path("src/tenk/api/examples.json")),
) -> None:
    """Pick the demo's example questions from graded evaluation answers.

    Keeps answers graded correct and fully faithful, and unanswerable questions that were
    declined, then replays each through the live retrieval + answer path with the LLM cache
    only (TENK_LLM_OFFLINE), so every example is answered from cache, for free.
    """
    import os

    from tenk.answer import Answerer
    from tenk.db import connect
    from tenk.retrieval.pipeline import DEFAULT_VARIANT, VARIANTS, RetrievalPipeline

    os.environ["TENK_LLM_OFFLINE"] = "1"
    candidates = []
    for path in sorted(results.glob("*/*.answers.jsonl")):
        for line in path.read_text().splitlines():
            r = json.loads(line)
            m, declined = r["metrics"], r["answer"]["abstained"]
            good = (declined and not r["answerable"]) or (
                not declined and m.get("correct") == 1 and m.get("fully_faithful") == 1
            )
            if good and r["question"] not in {c[1] for c in candidates}:
                candidates.append((r["type"], r["question"], declined))
    groups: dict[str, list[str]] = {g: [] for g in EXAMPLE_GROUPS}
    with connect() as conn:
        pipeline = RetrievalPipeline(conn, VARIANTS[DEFAULT_VARIANT]("structured"))
        for qtype, question, declined in candidates:
            try:
                answer = Answerer().answer(question, pipeline.search(question, 30)[:8])
            except LookupError:
                continue  # retrieval differs from the evaluated run, so not cached
            if answer.abstained == declined:
                groups[_example_group(qtype, question)].append(question)
    payload = [{"id": g, "label": label, "hint": hint, "questions": groups[g]}
               for g, (label, hint) in EXAMPLE_GROUPS.items()]  # fmt: skip
    out.write_text(json.dumps(payload, indent=2) + "\n")
    typer.echo(", ".join(f"{g}: {len(q)}" for g, q in groups.items()) + f" (of {len(candidates)})")


if __name__ == "__main__":
    app()
