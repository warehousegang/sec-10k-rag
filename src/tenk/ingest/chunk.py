"""Chunking strategies.

Two chunkers, so their effect on retrieval can be measured rather than asserted:

* ``fixed``: the naive baseline. Flatten the filing to text and cut it into windows of N
  words with overlap, ignoring structure. Chunks still record the Item and page they start
  on, so citations work, but a window freely straddles two sections or half a table.

* ``structured``: respects the parse. A chunk never crosses an Item boundary, paragraphs are
  packed whole up to the budget, tables become their own chunks (split by rows with the
  header row repeated when large), and each chunk carries a short context header
  (company, fiscal year, Item, sub-heading) that is embedded with it but not shown as the
  passage text.

Word counts stand in for tokens: BERT-style tokenizers average ~1.3 tokens per English word, so
a 300-word budget stays under its 512-token window with the header included.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from tenk.ingest.parse import ITEM_TITLES, Block, ParsedFiling


@dataclass
class Chunk:
    idx: int
    kind: str  # "text" | "table" | "mixed"
    item: str
    heading: str
    page_start: int
    page_end: int
    text: str  # the passage as shown to a reader and cited
    embed_text: str  # what is embedded (may add a context header)

    @property
    def n_words(self) -> int:
        return len(self.text.split())

    @property
    def content_hash(self) -> str:
        normalized = re.sub(r"\W+", " ", self.text.lower()).strip()
        return hashlib.sha1(normalized.encode()).hexdigest()


@dataclass(frozen=True)
class DocContext:
    company: str
    ticker: str
    fiscal_year: int


def _words(text: str) -> list[str]:
    return text.split()


def chunk_fixed(parsed: ParsedFiling, ctx: DocContext, size: int = 300, overlap: int = 50):
    """Naive sliding window over the flattened document."""
    # Track, for every word, the block it came from so chunks can report item/page.
    words: list[str] = []
    origin: list[Block] = []
    for block in parsed.blocks:
        w = _words(block.text)
        words.extend(w)
        origin.extend([block] * len(w))

    chunks = []
    step = size - overlap
    for n, start in enumerate(range(0, max(len(words) - overlap, 1), step)):
        end = min(start + size, len(words))
        text = " ".join(words[start:end])
        first, last = origin[start], origin[end - 1]
        chunks.append(
            Chunk(n, "mixed", first.item, first.heading, first.page, last.page, text, text)
        )
    return chunks


def _context_header(ctx: DocContext, item: str, heading: str) -> str:
    item_title = ITEM_TITLES.get(item, "Cover and front matter")
    parts = [f"{ctx.company} ({ctx.ticker}) Form 10-K, fiscal year {ctx.fiscal_year}"]
    parts.append(f"Item {item}. {item_title}" if item != "front" else item_title)
    if heading:
        parts.append(heading)
    return " | ".join(parts)


def _split_table(md: str, size: int) -> list[str]:
    lines = md.split("\n")
    if len(" ".join(lines).split()) <= size:
        return [md]
    header = lines[:2] if len(lines) > 1 and lines[1].startswith("| ---") else lines[:1]
    body = lines[len(header) :]
    parts, current, count = [], [], 0
    header_words = len(" ".join(header).split())
    for line in body:
        n = len(line.split())
        if current and count + n + header_words > size:
            parts.append("\n".join(header + current))
            current, count = [], 0
        current.append(line)
        count += n
    if current:
        parts.append("\n".join(header + current))
    return parts


def chunk_structured(
    parsed: ParsedFiling,
    ctx: DocContext,
    size: int = 300,
    overlap: int = 40,
    context_header: bool = True,
):
    chunks: list[Chunk] = []

    def emit(kind: str, blocks: list[Block], text: str) -> None:
        first, last = blocks[0], blocks[-1]
        header = _context_header(ctx, first.item, first.heading)
        chunks.append(
            Chunk(
                len(chunks), kind, first.item, first.heading, first.page, last.page,
                text, f"{header}\n\n{text}" if context_header else text,
            )
        )  # fmt: skip

    buffer: list[Block] = []
    carried = 0  # how many blocks at the front of `buffer` are overlap already emitted

    def flush() -> None:
        nonlocal carried
        if len(buffer) <= carried:
            buffer.clear()
            carried = 0
            return
        emit("text", list(buffer), "\n\n".join(b.text for b in buffer))
        # Carry the tail of the previous chunk forward as overlap, within the same item.
        tail, n = [], 0
        for b in reversed(buffer):
            n += len(_words(b.text))
            if n > overlap:
                break
            tail.insert(0, b)
        if len(tail) == len(buffer):
            tail = []
        buffer[:] = tail
        carried = len(tail)

    for block in parsed.blocks:
        if buffer and block.item != buffer[-1].item:
            flush()
            buffer.clear()  # never overlap across an Item boundary
            carried = 0
        if block.kind == "table":
            flush()
            for part in _split_table(block.text, size):
                emit("table", [block], part)
            continue
        n = len(_words(block.text))
        if n > size:  # a single very long paragraph: window it on its own
            flush()
            buffer.clear()
            carried = 0
            w = _words(block.text)
            for start in range(0, len(w), size - overlap):
                emit("text", [block], " ".join(w[start : start + size]))
            continue
        if buffer and sum(len(_words(b.text)) for b in buffer) + n > size:
            flush()
        buffer.append(block)
    flush()
    return chunks


def chunk_structured_no_header(parsed: ParsedFiling, ctx: DocContext):
    """Ablation: structure-aware boundaries, but embed the passage alone."""
    return chunk_structured(parsed, ctx, context_header=False)


CHUNKERS = {
    "fixed": chunk_fixed,
    "structured": chunk_structured,
    "structured_nohdr": chunk_structured_no_header,
}


def dedupe(chunks: list[Chunk]) -> list[Chunk]:
    """Drop exact (normalized) duplicate passages within a filing, keeping the first."""
    seen: set[str] = set()
    out = []
    for c in chunks:
        if c.content_hash in seen or c.n_words < 5:
            continue
        seen.add(c.content_hash)
        out.append(c)
    for i, c in enumerate(out):
        c.idx = i
    return out
