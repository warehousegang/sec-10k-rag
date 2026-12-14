"""Turn a written answer into a short script that reads well through a speech engine.

Pure and deterministic: no LLM, no I/O.
"""

import re
from collections.abc import Callable

MAX_SENTENCES = 3
MAX_WORDS = 70

EMPTY_ANSWER = "Sorry, I don't have an answer for that."
ABSTAINED = "I couldn't find that in the filings I have."
SOURCES = "The sources are on screen."

# Abbreviations whose trailing period never ends a sentence. "No.", "etc." and a single
# capital letter ("Class A.") are deliberately absent: they can end one.
_NON_BREAKING = {
    "u.s.",
    "u.k.",
    "u.s.a.",
    "inc.",
    "corp.",
    "co.",
    "ltd.",
    "llc.",
    "plc.",
    "vs.",
    "approx.",
    "mr.",
    "mrs.",
    "ms.",
    "dr.",
    "st.",
    "e.g.",
    "i.e.",
}

_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_SCALES = {"t": "trillion", "b": "billion", "m": "million", "k": "thousand"}
_ORDINALS = {"1": "first", "2": "second", "3": "third", "4": "fourth"}

_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_CITATION = re.compile(r"\s*\[\s*\d+(?:\s*[,;–-]\s*\d+)*\s*\]")
_LINE_PREFIX = re.compile(r"^(?:#+\s*|>\s*|[-*+•]\s+|\d+[.)]\s+)+")
_RULE = re.compile(r"^[-*_=\s]{3,}$")
_MONEY = re.compile(rf"\$\s?({_NUM})(?:\s?((?i:trillion|billion|million|thousand)|[TBMK])\b)?")
_PERCENT = re.compile(rf"({_NUM})\s?%")
_FY4 = re.compile(r"\bFY\s?(\d{4})\b")
_FY2 = re.compile(r"\bFY\s?(\d{2})\b")
_RANGE = re.compile(r"\b(\d{4})\s?[–—-]\s?(?:fiscal\s+)?(\d{4})\b")
_QUARTER = re.compile(r"\bQ([1-4])\b")
_VS = re.compile(r"\bvs\.", re.IGNORECASE)
_APPROX = re.compile(r"\bapprox\.", re.IGNORECASE)
_BREAK = re.compile(r"([.!?]+)[\"')]*\s+")


def _sub(pattern: re.Pattern[str], fn: Callable[[re.Match[str]], str], text: str) -> str:
    """Substitute, capitalising the replacement when it starts a sentence."""

    def repl(m: re.Match[str]) -> str:
        out = fn(m)
        before = text[: m.start()].rstrip()
        last = before.split()[-1].lower().lstrip("\"'(") if before else ""
        if out and (not before or (before[-1] in ".!?" and last not in _NON_BREAKING)):
            out = out[0].upper() + out[1:]
        return out

    return pattern.sub(repl, text)


def _money(m: re.Match[str]) -> str:
    scale = m.group(2)
    if scale:
        return f"{m.group(1)} {_SCALES[scale[0].lower()]} dollars"
    return f"{m.group(1)} dollars"


def _speakable(text: str) -> str:
    text = _sub(_MONEY, _money, text)
    text = _sub(_PERCENT, lambda m: f"{m.group(1)} percent", text)
    text = _sub(_FY4, lambda m: f"fiscal {m.group(1)}", text)
    text = _sub(_FY2, lambda m: f"fiscal 20{m.group(1)}", text)
    text = _sub(_RANGE, lambda m: f"{m.group(1)} to {m.group(2)}", text)
    text = _sub(_QUARTER, lambda m: f"the {_ORDINALS[m.group(1)]} quarter", text)
    text = _sub(_VS, lambda _m: "versus", text)
    text = _sub(_APPROX, lambda _m: "about", text)
    return text


def _clean(text: str) -> str:
    """Strip citations and markdown; return one line of plain prose."""
    lines = []
    for raw in text.splitlines():
        line = _LINK.sub(r"\1", raw)
        line = _CITATION.sub("", line).strip()
        if _RULE.match(line):
            continue
        line = _LINE_PREFIX.sub("", line)
        line = line.replace("*", "").replace("`", "")
        line = " ".join(line.split())
        if not line:
            continue
        if line[-1] not in ".!?:;":
            line += "."
        lines.append(line)
    return " ".join(lines)


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    start = 0
    for m in _BREAK.finditer(text):
        end_of_sentence = m.start() + len(m.group(1))
        run = m.group(1)
        if run == ".":
            chunk = text[start:end_of_sentence]
            last = chunk.split()[-1].lower().lstrip("\"'(")
            nxt = text[m.end() : m.end() + 1]
            if last in _NON_BREAKING or nxt.islower():
                continue
        out.append(text[start:end_of_sentence].strip())
        start = m.end()
    rest = text[start:].strip()
    if rest:
        out.append(rest)
    return out


def _cut_long(sentence: str) -> str:
    """Cut an over-long sentence at the last clause comma within the word limit."""
    prefix = " ".join(sentence.split()[:MAX_WORDS]) + " "
    commas = list(re.finditer(r",\s", prefix))  # a clause break, never "1,200"
    cut = prefix[: commas[-1].start()] if commas else prefix
    cut = cut.rstrip(" ,;:.!?—–-")
    return cut + "."


def _shorten(text: str) -> str:
    chosen: list[str] = []
    total = 0
    for sentence in _sentences(text)[:MAX_SENTENCES]:
        n = len(sentence.split())
        if not chosen and n > MAX_WORDS:
            return _cut_long(sentence)
        if total + n > MAX_WORDS:
            break
        chosen.append(sentence)
        total += n
    return " ".join(chosen)


def to_speech(
    text: str,
    *,
    abstained: bool,
    has_citations: bool,
    suggestion: str | None = None,
) -> str:
    if abstained:
        out = ABSTAINED
        if suggestion and suggestion.strip():
            out += f" You could ask: {suggestion.strip()}"
        return out
    cleaned = _clean(text or "")
    if not cleaned:
        return EMPTY_ANSWER
    out = _shorten(_speakable(cleaned))
    if has_citations:
        out += f" {SOURCES}"
    return out
