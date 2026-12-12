"""Run a retriever over the golden set and write per-question and aggregate results."""

from __future__ import annotations

import json
import re
import statistics
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

from tenk.eval.golden import GoldenQuestion, matches
from tenk.eval.metrics import hit_at_k, ndcg_at_k, recall_at_k, reciprocal_rank
from tenk.retrieval.base import Retriever

KS = (1, 5, 10, 20)


@dataclass
class QuestionResult:
    id: str
    type: str
    question: str
    latency_ms: float
    metrics: dict[str, float]
    retrieved: list[dict]  # top hits with the evidence items each one supports
    scope: dict | None = None  # the LLM's scope decision, when one was made


def evaluate_question(retriever: Retriever, q: GoldenQuestion, k_max: int) -> QuestionResult:
    start = time.perf_counter()
    hits = retriever.search(q.question, k=k_max)
    latency_ms = (time.perf_counter() - start) * 1000

    relevance = [
        {i for i, ev in enumerate(q.evidence) if matches(ev, h.ticker, h.fiscal_year, h.text)}
        for h in hits
    ]
    n = len(q.evidence)
    metrics = {"mrr": reciprocal_rank(relevance)}
    for k in KS:
        metrics[f"recall@{k}"] = recall_at_k(relevance, n, k)
        metrics[f"hit@{k}"] = hit_at_k(relevance, k)
        metrics[f"ndcg@{k}"] = ndcg_at_k(relevance, n, k)
    # Diagnostics: is the retriever in the right company, and in the right year's filing?
    # With three near-identical annual reports per company, these two separate cleanly.
    companies = {ev.ticker for ev in q.evidence}
    filings = {(ev.ticker, ev.fiscal_year) for ev in q.evidence}
    top = hits[:10]
    if top:
        metrics["company_precision@10"] = sum(h.ticker in companies for h in top) / len(top)
        metrics["filing_precision@10"] = sum(
            (h.ticker, h.fiscal_year) in filings for h in top
        ) / len(top)
    trace = getattr(retriever, "last_trace", None)
    if trace is not None and trace.llm.calls:
        metrics["llm_cost_usd"] = trace.llm.cost_usd
        metrics["llm_ms"] = trace.llm.latency_ms
    if trace is not None and trace.scope.get("tickers"):
        in_scope = {tuple(f) for f in trace.scope["filings"]}
        metrics["evidence_filings_in_scope"] = len(filings & in_scope) / len(filings)
    elif trace is not None:
        metrics["evidence_filings_in_scope"] = 1.0  # no filter applied: everything in scope
    retrieved = [
        {"rank": r + 1, "chunk_id": h.chunk_id, "score": round(h.score, 4), "ticker": h.ticker,
         "fiscal_year": h.fiscal_year, "item": h.item, "page": h.page_start,
         "supports": sorted(rel), "preview": h.text[:160]}
        for r, (h, rel) in enumerate(zip(hits, relevance, strict=True))
    ]  # fmt: skip
    result = QuestionResult(q.id, q.type, q.question, latency_ms, metrics, retrieved)
    if trace is not None and "llm_decision" in trace.scope:
        result.scope = trace.scope
    return result


def summarize(results: list[QuestionResult]) -> dict:
    def mean_metrics(rs: list[QuestionResult]) -> dict[str, float]:
        keys = {k for r in rs for k in r.metrics}
        return {
            k: round(statistics.fmean(r.metrics[k] for r in rs if k in r.metrics), 4)
            for k in sorted(keys)
        }

    by_type: dict[str, list[QuestionResult]] = defaultdict(list)
    for r in results:
        by_type[r.type].append(r)
    latencies = sorted(r.latency_ms for r in results)
    return {
        "n": len(results),
        "overall": mean_metrics(results),
        "by_type": {t: {"n": len(rs), **mean_metrics(rs)} for t, rs in sorted(by_type.items())},
        "latency_ms": {
            "p50": round(statistics.median(latencies), 1),
            "p95": round(latencies[int(0.95 * (len(latencies) - 1))], 1),
        },
    }


def run_eval(retriever: Retriever, questions: list[GoldenQuestion], out_dir: Path,
             k_max: int = 20) -> dict:  # fmt: skip
    answerable = [q for q in questions if q.answerable]
    results = [evaluate_question(retriever, q, k_max) for q in answerable]
    summary = {"retriever": retriever.name, **summarize(results)}
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", retriever.name.lower()).strip("_")
    (out_dir / f"{slug}.summary.json").write_text(json.dumps(summary, indent=2))
    with (out_dir / f"{slug}.questions.jsonl").open("w") as f:
        for r in results:
            f.write(json.dumps(asdict(r)) + "\n")
    return summary


COLUMN_LABELS = {
    "company_precision@10": "right company in top 10",
    "filing_precision@10": "right filing in top 10",
}


def markdown_table(summaries: list[dict]) -> str:
    cols = ["recall@5", "recall@10", "recall@20", "mrr", "ndcg@10", "hit@1",
            "company_precision@10", "filing_precision@10"]  # fmt: skip
    labels = [COLUMN_LABELS.get(c, c) for c in cols]
    lines = ["| Retriever | " + " | ".join(labels) + " | p50 ms |",
             "|---|" + "---:|" * (len(cols) + 1)]  # fmt: skip
    for s in summaries:
        o = s["overall"]
        lines.append(f"| {s['retriever']} | " + " | ".join(f"{o[c]:.3f}" for c in cols)
                     + f" | {s['latency_ms']['p50']:.0f} |")  # fmt: skip
    return "\n".join(lines)


def markdown_by_type(summaries: list[dict], metric: str = "recall@10") -> str:
    """One row per retriever, one column per question type, for a single metric."""
    types = sorted({t for s in summaries for t in s["by_type"]})
    counts = {t: summaries[0]["by_type"][t]["n"] for t in types}
    header = " | ".join(f"{t} (n={counts[t]})" for t in types)
    lines = [f"| {metric} | {header} |", "|---|" + "---:|" * len(types)]
    for s in summaries:
        cells = " | ".join(f"{s['by_type'][t][metric]:.3f}" for t in types)
        lines.append(f"| {s['retriever']} | {cells} |")
    return "\n".join(lines)
