from pathlib import Path

from tenk.ingest.parse import parse_10k

FIXTURE = Path(__file__).parent / "fixtures" / "mini_10k.htm"


def parsed():
    return parse_10k(FIXTURE.read_bytes())


def test_hidden_xbrl_is_dropped():
    assert not any("hidden xbrl" in b.text for b in parsed().blocks)


def test_items_assigned_from_body_not_table_of_contents():
    p = parsed()
    by_text = {b.text: b for b in p.blocks}
    assert (
        by_text["Acme designs and sells rocket-powered roller skates to coyotes worldwide."].item
        == "1"
    )
    risk = next(b for b in p.blocks if b.text.startswith("Our products may fail"))
    assert risk.item == "1A"  # "See Item 7" in running text is not a heading
    assert next(b for b in p.blocks if b.text.startswith("Net sales increased")).item == "7"
    assert list(p.items) == ["1", "1A", "7"]


def test_subheadings_and_pages():
    p = parsed()
    comp = next(b for b in p.blocks if b.text.startswith("The market for desert"))
    assert comp.heading == "Competition"
    assert comp.page == 2
    assert next(b for b in p.blocks if b.text.startswith("Our products")).page == 3
    assert next(b for b in p.blocks if b.text.startswith("Net sales increased")).page == 4


def test_page_numbers_are_removed():
    assert not any(b.text == "3" for b in parsed().blocks)


def test_table_cells_are_merged():
    table = next(b for b in parsed().blocks if b.kind == "table" and "Net sales" in b.text)
    assert "| Net sales | $4,200 | $3,750 |" in table.text
    assert "| Operating margin | 18.5% | (2.1)% |" in table.text
