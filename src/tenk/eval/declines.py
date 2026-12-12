"""Evaluation of decline notes: when the system declines, is its explanation grounded?

For every declined question in the evaluation sets, the note is generated from the same
top passages and graded by Haiku against those passages:

* grounded: every factual statement in the note is supported by the passages.
* no_answer: the note does not answer the question after all (which would mean the decline
  was wrong or the note contradicts it).
* plain: the note talks about the companies' reports, not about passages, documents or
  itself.

The decision to decline is not re-made here: it comes from the answer call, which is
unchanged, so the abstention numbers in RESULTS.md still hold.
"""

from __future__ import annotations

from tenk.answer import DeclineNote, passage_title
from tenk.llm import FAST_MODEL, CallStats, get_llm
from tenk.retrieval.base import Hit

NOTE_SYSTEM = """\
A question-answering system over companies' 10-K reports declined to answer a question and
wrote a short note explaining why. Grade the note against the report passages it was given.
- grounded: every factual statement in the note (figures, events, what a report does or
  doesn't say) is supported by the passages. Saying a company or year isn't covered counts
  as supported when no passage is from it.
- no_answer: the note does not, after all, answer the question.
- plain: the note refers to "the reports", a company's report or what is "covered here",
  never to passages, excerpts, documents, an index or itself."""

NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "grounded": {"type": "boolean"},
        "no_answer": {"type": "boolean"},
        "plain": {"type": "boolean"},
    },
    "required": ["reason", "grounded", "no_answer", "plain"],
    "additionalProperties": False,
}


def grade_note(question: str, note: DeclineNote, hits: list[Hit]) -> tuple[dict, CallStats]:
    passages = "\n\n".join(f"[{passage_title(h)}]\n{h.text}" for h in hits)
    user = f"Question: {question}\n\nNote: {note.text}\n\nPassages:\n{passages}"
    return get_llm().json(model=FAST_MODEL, system=NOTE_SYSTEM, user=user,
                          schema=NOTE_SCHEMA, max_tokens=2048, effort="low")  # fmt: skip
