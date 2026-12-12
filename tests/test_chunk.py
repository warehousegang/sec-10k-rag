from tenk.ingest.chunk import DocContext, chunk_fixed, chunk_structured, dedupe
from tenk.ingest.parse import Block, ParsedFiling

CTX = DocContext("Acme Corp", "ACME", 2025)


def filing():
    blocks = []
    for i in range(30):
        blocks.append(
            Block("text", f"Business paragraph {i} " + "word " * 40, 1 + i // 10, item="1")
        )
    blocks.append(Block("table", "| a | b |\n| --- | --- |\n| 1 | 2 |", 4, item="7"))
    for i in range(5):
        blocks.append(
            Block(
                "text",
                f"MD&A paragraph {i} " + "word " * 40,
                4,
                item="7",
                heading="Results of Operations",
            )
        )
    return ParsedFiling(blocks=blocks, n_pages=4)


def test_structured_never_crosses_items():
    chunks = chunk_structured(filing(), CTX)
    for c in chunks:
        assert ("Business paragraph" in c.text) != ("MD&A paragraph" in c.text) or c.kind == "table"
    assert all(c.n_words <= 300 for c in chunks)


def test_structured_tables_are_their_own_chunk_and_headers_are_embedded():
    chunks = chunk_structured(filing(), CTX)
    tables = [c for c in chunks if c.kind == "table"]
    assert len(tables) == 1 and tables[0].item == "7"
    mdna = next(c for c in chunks if "MD&A paragraph" in c.text)
    assert mdna.embed_text.startswith("Acme Corp (ACME) Form 10-K, fiscal year 2025 | Item 7.")
    assert "Results of Operations" in mdna.embed_text
    assert "Acme Corp" not in mdna.text


def test_no_overlap_only_chunks():
    chunks = chunk_structured(filing(), CTX)
    texts = [c.text for c in chunks]
    for a, b in zip(texts, texts[1:]):
        assert not a.endswith(b)


def test_fixed_windows_overlap():
    chunks = chunk_fixed(filing(), CTX, size=100, overlap=20)
    assert all(c.n_words <= 100 for c in chunks)
    assert chunks[0].text.split()[-20:] == chunks[1].text.split()[:20]


def test_dedupe():
    chunks = chunk_structured(filing(), CTX)
    doubled = chunks + chunk_structured(filing(), CTX)
    assert len(dedupe(doubled)) == len(chunks)
