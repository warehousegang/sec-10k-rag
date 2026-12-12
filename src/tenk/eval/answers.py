"""Generation evaluation: is the answer right, grounded, correctly cited, and does the
system decline when it should?

Per question:

* abstention: unanswerable questions should get "I don't know"; answerable ones should not.
* correctness (answerable, answered): Haiku compares the answer with the reference answer
  in the golden set: correct / partially correct / incorrect, and whether it addresses the
  question at all (answer relevance).
* faithfulness: Haiku splits nothing itself; the answer arrives already split into spans by
  the API, each with the passage text it cites. For each span that states a fact the grader
  says whether the span's own citations support it (citation support) and whether any
  passage given to the model does (faithfulness). An uncited claim fails the first.
* citation accuracy (deterministic, no LLM): a citation is correct when the cited passage
  holds one of the question's gold evidence quotes (the same matcher as retrieval eval);
  evidence recall is the share of gold evidence items cited at least once.
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from tenk.answer import Answer
from tenk.eval.golden import GoldenQuestion, matches
from tenk.llm import FAST_MODEL, CallStats, get_llm
from tenk.retrieval.base import Hit

CORRECTNESS_SYSTEM = """\
You grade answers to questions about companies' 10-K filings against a reference answer.
- correct: states the key fact(s) of the reference (figures may be rounded or in other
  units; extra accurate detail is fine).
- partially_correct: gets part of it (e.g. one of two requested facts, right figure but
  wrong period label) without stating anything that contradicts the reference.
- incorrect: wrong or contradicting figures, wrong company or period, or misses the point.
addresses_question: whether the answer responds to what was asked (regardless of accuracy)."""

CORRECTNESS_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "verdict": {"type": "string", "enum": ["correct", "partially_correct", "incorrect"]},
        "addresses_question": {"type": "boolean"},
    },
    "required": ["reason", "verdict", "addresses_question"],
    "additionalProperties": False,
}

FAITHFULNESS_SYSTEM = """\
You check whether an answer is grounded in source passages. The answer is split into
numbered spans; each span lists the text it cites. For every span decide:
- claim: does it state a fact about a company (figures, events, reasons)? Connective text,
  restating the question, or "I don't know" is not a claim.
- cited_support: if it is a claim, is it fully supported by the span's own cited text
  (false when it cites nothing)? Arithmetic on stated figures (a difference, a ratio) counts
  as supported when the inputs are cited and the arithmetic is right.
- passage_support: if it is a claim, is it fully supported by the passages as a whole?
For spans with no claim, set both supports to true."""

FAITHFULNESS_SCHEMA = {
    "type": "object",
    "properties": {
        "spans": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "span": {"type": "integer"},
                    "claim": {"type": "boolean"},
                    "cited_support": {"type": "boolean"},
                    "passage_support": {"type": "boolean"},
                },
                "required": ["span", "claim", "cited_support", "passage_support"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["spans"],
    "additionalProperties": False,
}


@dataclass
class AnswerResult:
    id: str
    type: str
    question: str
    answerable: bool
    answer: dict
    metrics: dict[str, float]
    grades: dict


def grade_correctness(q: GoldenQuestion, a: Answer) -> tuple[dict, CallStats]:
    user = f"Question: {q.question}\n\nReference answer: {q.answer}\n\nAnswer to grade: {a.text}"
    return get_llm().json(model=FAST_MODEL, system=CORRECTNESS_SYSTEM, user=user,
                          schema=CORRECTNESS_SCHEMA, effort="low")  # fmt: skip


def grade_faithfulness(a: Answer, passages: dict[int, Hit]) -> tuple[dict, CallStats]:
    lines = ["Passages given to the answering model:"]
    for i, cid in enumerate(a.passages, 1):
        h = passages[cid]
        lines.append(f"<passage {i}: {h.ticker} FY{h.fiscal_year}>\n{h.text}\n</passage>")
    lines.append("\nAnswer spans:")
    for i, s in enumerate(a.segments, 1):
        cited = " | ".join(c["cited_text"] for c in s["citations"]) or "(nothing)"
        lines.append(f"<span {i}>\n{s['text']}\n</span>\n<cites {i}>\n{cited}\n</cites>")
    return get_llm().json(model=FAST_MODEL, system=FAITHFULNESS_SYSTEM, user="\n".join(lines),
                          schema=FAITHFULNESS_SCHEMA, max_tokens=4096, effort="low")  # fmt: skip


def score_answer(q: GoldenQuestion, a: Answer, passages: dict[int, Hit],
                 grade: bool = True) -> AnswerResult:  # fmt: skip
    m: dict[str, float] = {"abstained": float(a.abstained)}
    grades: dict = {}
    cost = CallStats()
    if q.answerable and not a.abstained:
        # Deterministic citation accuracy against the gold evidence.
        correct = [
            any(matches(ev, passages[c.chunk_id].ticker, passages[c.chunk_id].fiscal_year,
                        passages[c.chunk_id].text) for ev in q.evidence)
            for c in a.citations
        ]  # fmt: skip
        m["n_citations"] = len(a.citations)
        if a.citations:
            m["citation_precision"] = sum(correct) / len(correct)
        cited_chunks = {c.chunk_id for c in a.citations}
        m["evidence_cited"] = sum(
            any(matches(ev, passages[cid].ticker, passages[cid].fiscal_year, passages[cid].text)
                for cid in cited_chunks)
            for ev in q.evidence
        ) / len(q.evidence)  # fmt: skip
        m["evidence_in_passages"] = sum(
            any(matches(ev, h.ticker, h.fiscal_year, h.text) for h in passages.values())
            for ev in q.evidence
        ) / len(q.evidence)
        if grade:
            g, s = grade_correctness(q, a)
            cost.add(s)
            grades["correctness"] = g
            m["correct"] = float(g["verdict"] == "correct")
            m["correct_or_partial"] = float(g["verdict"] != "incorrect")
            m["relevant"] = float(g["addresses_question"])
    if grade and not a.abstained and a.segments:
        g, s = grade_faithfulness(a, passages)
        cost.add(s)
        grades["faithfulness"] = g
        claims = [x for x in g["spans"] if x["claim"]]
        if claims:
            m["faithfulness"] = sum(x["passage_support"] for x in claims) / len(claims)
            m["citation_support"] = sum(x["cited_support"] for x in claims) / len(claims)
            m["fully_faithful"] = float(all(x["passage_support"] for x in claims))
    m["answer_cost_usd"] = a.llm.cost_usd
    m["grading_cost_usd"] = cost.cost_usd
    return AnswerResult(q.id, q.type, q.question, q.answerable, a.to_dict(), m, grades)


def summarize_answers(results: list[AnswerResult]) -> dict:
    def mean(rs: list[AnswerResult], key: str) -> float | None:
        vals = [r.metrics[key] for r in rs if key in r.metrics]
        return round(statistics.fmean(vals), 4) if vals else None

    ans = [r for r in results if r.answerable]
    unans = [r for r in results if not r.answerable]
    answered = [r for r in ans if not r.metrics["abstained"]]
    responded = [r for r in results if not r.metrics["abstained"]]

    def share(rs: list[AnswerResult], key: str) -> float | None:
        """Mean over all of `rs`, counting a missing metric (an abstention) as 0."""
        return round(sum(r.metrics.get(key, 0) for r in rs) / len(rs), 4) if rs else None

    out = {
        "n": len(results),
        "n_answerable": len(ans),
        "n_unanswerable": len(unans),
        # Over all answerable questions: an abstention counts as not correct.
        "correct": share(ans, "correct"),
        "correct_or_partial": share(ans, "correct_or_partial"),
        "false_abstention": mean(ans, "abstained"),
        "correct_abstention": mean(unans, "abstained"),
        # Over answered questions only.
        "correct_when_answered": mean(answered, "correct"),
        "relevance": mean(answered, "relevant"),
        "faithfulness": mean(responded, "faithfulness"),
        "fully_faithful": mean(responded, "fully_faithful"),
        "citation_support": mean(responded, "citation_support"),
        "citation_precision": mean(answered, "citation_precision"),
        "evidence_cited": mean(answered, "evidence_cited"),
        "evidence_in_passages": mean(answered, "evidence_in_passages"),
        "answer_cost_usd_mean": mean(results, "answer_cost_usd"),
        "grading_cost_usd_total": round(sum(r.metrics["grading_cost_usd"] for r in results), 4),
    }
    by_type: dict[str, list[AnswerResult]] = defaultdict(list)
    for r in results:
        by_type[r.type].append(r)
    out["by_type"] = {
        t: {"n": len(rs), "abstained": mean(rs, "abstained"), "correct": mean(rs, "correct")}
        for t, rs in sorted(by_type.items())
    }
    return out


def write_results(results: list[AnswerResult], summary: dict, out_dir: Path, slug: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{slug}.summary.json").write_text(json.dumps(summary, indent=2))
    with (out_dir / f"{slug}.answers.jsonl").open("w") as f:
        for r in results:
            f.write(json.dumps(r.__dict__, default=str) + "\n")
