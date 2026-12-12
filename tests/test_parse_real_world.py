"""Parser behaviour on layouts seen in real filings but absent from the tidy fixture."""

from tenk.ingest.parse import EXHIBIT_13, parse_10k


def _page(body: str) -> str:
    return f'<div style="page-break-after:always">{body}</div><hr/>'


def test_a_page_break_marked_twice_counts_once():
    html = "<html><body>" + _page("<p>one</p>") + _page("<p>two</p>") + "<p>three</p></body></html>"
    pages = {b.text: b.page for b in parse_10k(html.encode()).blocks}
    assert pages == {"one": 1, "two": 2, "three": 3}


def test_running_headers_and_numbered_footers_are_removed():
    pages = []
    for n in range(1, 8):
        pages.append(
            _page(
                "<p>TABLE OF CONTENTS RISK FACTORS</p>"
                f"<p>Paragraph {n} discusses a different risk in some detail.</p>"
                f"<p>2025 FORM 10-K {n}</p>"
            )
        )
    parsed = parse_10k(("<html><body>" + "".join(pages) + "</body></html>").encode())
    texts = [b.text for b in parsed.blocks]
    assert texts.count("RISK FACTORS") == 1  # kept once, where it first appears
    assert not any("FORM 10-K" in t for t in texts)
    assert sum(t.startswith("Paragraph") for t in texts) == 7


def test_sections_without_item_labels_are_found_by_title():
    html = b"""<html><body>
    <p><b>RISK FACTORS</b></p><p>Competition could hurt our business in many ways.</p>
    <p><b>Management's Discussion and Analysis of Financial Condition</b></p>
    <p>Revenue grew because more customers bought more things.</p>
    <p><b>LEGAL PROCEEDINGS</b></p><p>We are party to ordinary routine litigation.</p>
    </body></html>"""
    parsed = parse_10k(html)
    item_of = {b.text: b.item for b in parsed.blocks}
    assert item_of["Competition could hurt our business in many ways."] == "1A"
    assert item_of["Revenue grew because more customers bought more things."] == "7"
    assert item_of["We are party to ordinary routine litigation."] == "3"


def test_exhibit_13_is_appended_after_the_primary_document():
    primary = b"<html><body><p>Item 7. MD&amp;A is incorporated by reference.</p></body></html>"
    exhibit = b"<html><body><p><b>Net Interest Income</b></p><p>Net interest income fell.</p></body></html>"
    parsed = parse_10k(primary, [exhibit])
    last = parsed.blocks[-1]
    assert last.item == EXHIBIT_13 and last.heading == "Net Interest Income"
    assert last.page > parsed.blocks[0].page
