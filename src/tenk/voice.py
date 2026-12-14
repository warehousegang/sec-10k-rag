"""Turn a written answer into a short script that sounds right through a speech engine.

Pure and deterministic: no LLM, no I/O.
"""

import re

MAX_SENTENCES = 3
MAX_WORDS = 70

ABSTAIN = "I couldn't find that in the filings I have."
SOURCES = "The sources are on screen."
EMPTY = "Sorry, I don't have an answer for that."

_ABBREVIATIONS = frozenset(
    ["inc.", "corp.", "co.", "ltd.", "llc.", "mr.", "mrs.", "ms.", "dr.", "st.", "no."]
    + ["e.g.", "i.e.", "etc.", "u.s.", "u.k."]
)
_QUARTERS = {"1": "first", "2": "second", "3": "third", "4": "fourth"}
_SCALES = {"b": "billion", "m": "million", "t": "trillion"}


def _money(m: re.Match) -> str:
    scale = m.group(2).lower()
    return f"{m.group(1)} {_SCALES.get(scale, scale)} dollars"


def _strip_markup(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # links
    text = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", "", text)  # [n] and [n, m]
    lines = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:#+\s*|[-*+•]\s+|\d+[.)]\s+)", "", line)
        line = re.sub(r"[*`#]", "", line).strip()
        if line and line[-1] not in ".!?":
            line += "."
        lines.append(line)
    return " ".join(line for line in lines if line)


def _speakable(text: str) -> str:
    text = re.sub(
        r"\$(\d[\d,]*(?:\.\d+)?)\s?(billion|million|trillion|[BMT])\b",
        _money,
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s?%", r"\1 percent", text)
    text = re.sub(r"\bFY\s?(\d{4})\b", r"fiscal \1", text)
    text = re.sub(r"\b(\d{4})\s?[–-]\s?(\d{4})\b", r"\1 to \2", text)
    text = re.sub(r"\bQ([1-4])\b", lambda m: f"the {_QUARTERS[m.group(1)]} quarter", text)
    text = re.sub(r"\bvs\.", "versus", text, flags=re.IGNORECASE)
    text = re.sub(r"\bapprox\.", "about", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def _is_abbreviation(token: str) -> bool:
    return token.lower() in _ABBREVIATIONS or re.fullmatch(r"(?:[A-Za-z]\.)+", token) is not None


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    current = ""
    for token in text.split(" "):
        current = f"{current} {token}" if current else token
        if re.search(r"[.!?][\"')]*$", token) and not _is_abbreviation(token):
            out.append(current)
            current = ""
    if current:
        out.append(current)
    return out


def _cut_long(sentence: str) -> str:
    head = " ".join(sentence.split()[:MAX_WORDS])
    comma = head.rfind(",")
    if comma > 0:
        head = head[:comma]
    return head.rstrip(",;:. ") + "."


def _shorten(text: str) -> str:
    sentences = _sentences(text)
    if not sentences:
        return ""
    if len(sentences[0].split()) > MAX_WORDS:
        return _cut_long(sentences[0])
    kept: list[str] = []
    words = 0
    for sentence in sentences[:MAX_SENTENCES]:
        n = len(sentence.split())
        if words + n > MAX_WORDS:
            break
        kept.append(sentence)
        words += n
    return " ".join(kept)


def to_speech(
    text: str, *, abstained: bool, has_citations: bool, suggestion: str | None = None
) -> str:
    if abstained:
        return f"{ABSTAIN} You could ask: {suggestion}" if suggestion else ABSTAIN
    body = _shorten(_speakable(_strip_markup(text or "")))
    if not body:
        return EMPTY
    body = body[0].upper() + body[1:]
    return f"{body} {SOURCES}" if has_citations else body
