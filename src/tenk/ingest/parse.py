"""Structure-aware parsing of 10-K HTML into an ordered list of blocks.

A 10-K's primary document is inline-XBRL HTML: deeply nested <div>/<span> soup, tables used
for both layout and data, and page breaks expressed as CSS. The parser recovers what the
retriever and the citations need:

* reading order, as a flat list of text and table blocks;
* the page each block sits on (from CSS page breaks), so a citation can say "p. 34";
* the 10-K Item each block belongs to (Item 1A Risk Factors, Item 7 MD&A, ...);
* the nearest sub-heading inside the Item (short, bold, standalone lines);
* tables rendered as Markdown rows, with the "$", ")" and "%" cells that EDGAR splits
  into their own columns glued back onto their numbers.

The table of contents also lists every Item, so heading candidates are de-duplicated by
keeping, for each Item, the occurrence followed by the most text (the real section).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import html as lxml_html

PARSER_VERSION = "2"

BLOCK_TAGS = {
    "p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "center", "pre",
    "section", "article", "td", "th", "tr", "ul", "ol", "table", "font", "br", "hr",
}  # fmt: skip
CONTAINER_TAGS = BLOCK_TAGS - {"font", "br", "td", "th", "tr"}
SKIP_TAGS = {"script", "style", "head", "title", "meta", "link"}

PAGE_BREAK_RE = re.compile(
    r"page-break-(before|after)\s*:\s*always|break-(before|after)\s*:\s*page"
)
HIDDEN_RE = re.compile(r"display\s*:\s*none")
BOLD_RE = re.compile(r"font-weight\s*:\s*(bold|[6-9]00)")
ITEM_RE = re.compile(
    r"^\s*item\s*(?P<num>1[0-6]|[1-9])\s*(?P<letter>[a-c])?\s*[\.:\-–—]*\s*(?P<title>.*)$",
    re.IGNORECASE,
)
WS_RE = re.compile(r"\s+")

# Canonical Item titles from Form 10-K, used when the filing's own heading is terse.
ITEM_TITLES = {
    "1": "Business",
    "1A": "Risk Factors",
    "1B": "Unresolved Staff Comments",
    "1C": "Cybersecurity",
    "2": "Properties",
    "3": "Legal Proceedings",
    "4": "Mine Safety Disclosures",
    "5": "Market for Registrant's Common Equity, Related Stockholder Matters and Issuer "
    "Purchases of Equity Securities",
    "6": "[Reserved]",
    "7": "Management's Discussion and Analysis of Financial Condition and Results of Operations",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
    "8": "Financial Statements and Supplementary Data",
    "9": "Changes in and Disagreements with Accountants on Accounting and Financial Disclosure",
    "9A": "Controls and Procedures",
    "9B": "Other Information",
    "9C": "Disclosure Regarding Foreign Jurisdictions that Prevent Inspections",
    "10": "Directors, Executive Officers and Corporate Governance",
    "11": "Executive Compensation",
    "12": "Security Ownership of Certain Beneficial Owners and Management and Related "
    "Stockholder Matters",
    "13": "Certain Relationships and Related Transactions, and Director Independence",
    "14": "Principal Accountant Fees and Services",
    "15": "Exhibits and Financial Statement Schedules",
    "16": "Form 10-K Summary",
    "EX-13": "Exhibit 13: Annual Report to Shareholders (incorporated by reference)",
}


@dataclass
class Block:
    kind: str  # "text" | "table"
    text: str
    page: int
    bold: bool = False
    item: str = "front"  # 10-K Item code, e.g. "1A"; "front" before Item 1
    heading: str = ""  # nearest sub-heading within the item


@dataclass
class ParsedFiling:
    blocks: list[Block]
    n_pages: int
    items: dict[str, str] = field(default_factory=dict)  # item code -> title


def clean(text: str) -> str:
    return WS_RE.sub(" ", text.replace("\xa0", " ").replace("​", "")).strip()


def _style(el) -> str:
    return (el.get("style") or "").lower()


def _is_bold(el) -> bool:
    """True if the element's visible text is entirely bold."""
    if el.tag in ("b", "strong") or BOLD_RE.search(_style(el)):
        return True
    texts = [t for t in el.xpath(".//text()") if t.strip()]
    if not texts:
        return False
    for t in texts:
        node = t.getparent()
        bold = False
        while node is not None and node is not el.getparent():
            if node.tag in ("b", "strong") or BOLD_RE.search(_style(node)):
                bold = True
                break
            node = node.getparent()
        if not bold:
            return False
    return True


def _cell_text(cell) -> str:
    return clean(cell.text_content())


def _merge_cells(cells: list[str]) -> list[str]:
    """Drop spacer cells and glue currency/percent/paren fragments onto their numbers."""
    out: list[str] = []
    for c in cells:
        if not c:
            continue
        if (
            out
            and (c in {")", "%", ")%", "%)"} or c.startswith(")"))
            and len(c) <= 3
            or out
            and out[-1] in {"$", "(", "$(", "($"}
        ):
            out[-1] += c
        else:
            out.append(c)
    return out


def table_to_markdown(table) -> tuple[str, int]:
    """Render a table as Markdown rows. Returns (markdown, number_of_non_empty_cells)."""
    rows = []
    for tr in table.xpath(".//tr"):
        cells = _merge_cells([_cell_text(td) for td in tr.xpath("./td|./th")])
        if cells:
            rows.append(cells)
    if not rows:
        return "", 0
    width = max(len(r) for r in rows)
    lines = []
    for i, r in enumerate(rows):
        lines.append("| " + " | ".join(r + [""] * (width - len(r))) + " |")
        if i == 0 and len(rows) > 1:
            lines.append("|" + " --- |" * width)
    return "\n".join(lines), sum(len(r) for r in rows)


class _Walker:
    def __init__(self, first_page: int = 1):
        self.blocks: list[Block] = []
        self.page = first_page
        self._page_has_content = False

    def _break(self, el) -> None:
        # Filings often mark one page break twice (an <hr> plus a page-break style on the
        # div around it), so a break only counts once something has been printed on the page.
        if (el.tag == "hr" or PAGE_BREAK_RE.search(_style(el))) and self._page_has_content:
            self.page += 1
            self._page_has_content = False

    def _emit_text(self, el, text: str) -> None:
        text = clean(text)
        if text:
            self.blocks.append(Block("text", text, self.page, bold=_is_bold(el)))
            self._page_has_content = True

    def walk(self, el) -> None:
        if not isinstance(el.tag, str) or el.tag in SKIP_TAGS:
            return
        tag = el.tag.split("}")[-1].lower()  # strip ix:/xbrli: namespaces
        style = _style(el)
        if HIDDEN_RE.search(style) or tag == "header":  # ix:header holds hidden XBRL facts
            return
        if "page-break-before" in style or "break-before" in style:
            self._break(el)
        if tag == "table":
            self._table(el)
        elif tag == "hr":
            self._break(el)
        elif not any(
            isinstance(c.tag, str) and c.tag.split("}")[-1].lower() in CONTAINER_TAGS
            for c in el.iterdescendants()
        ):
            # A leaf block: everything inside it is inline, so it reads as one paragraph.
            self._emit_text(el, el.text_content())
        else:
            if el.text and el.text.strip():
                self._emit_text(el, el.text)
            for child in el:
                self.walk(child)
                if child.tail and child.tail.strip():
                    self._emit_text(el, child.tail)
        if "page-break-after" in style or "break-after" in style:
            self._break(el)

    def _table(self, table) -> None:
        md, n_cells = table_to_markdown(table)
        if not md:
            return
        rows = md.count("\n") + 1
        # Layout tables (a heading or a bullet laid out with a table) read as plain text.
        if n_cells <= 3 or rows <= 1:
            text = clean(" ".join(c for c in md.replace("|", " ").split()))
            if text:
                self.blocks.append(Block("text", text, self.page, bold=_is_bold(table)))
                self._page_has_content = True
            return
        self.blocks.append(Block("table", md, self.page))
        self._page_has_content = True


def _item_candidate(block: Block) -> tuple[str, str] | None:
    if block.kind != "text" or len(block.text) > 250:
        return None
    m = ITEM_RE.match(block.text)
    if not m:
        return None
    code = m["num"] + (m["letter"] or "").upper()
    if code not in ITEM_TITLES:
        return None
    title = m["title"].strip(" .")
    # Cross-references in running text ("see Item 7 for ...") are long or lower-case.
    if title and title[0].islower():
        return None
    return code, title or ITEM_TITLES[code]


def _norm_title(text: str) -> str:
    text = text.lower().replace("’", "'").replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9']+", text))


# Some filers (Morgan Stanley, McDonald's, Honeywell) drop the "Item N." labels and use the
# section titles alone, sometimes in their own order. These are matched when too few
# labelled Items are found.
TITLE_ALIASES = {
    "1": ["business", "description of the business"],
    "1A": ["risk factors"],
    "1B": ["unresolved staff comments"],
    "1C": ["cybersecurity"],
    "2": ["properties"],
    "3": ["legal proceedings"],
    "5": ["market for registrant's common equity", "market for the registrant's common equity"],
    "7": ["management's discussion and analysis"],
    "7A": ["quantitative and qualitative disclosures about market risk"],
    "8": ["financial statements and supplementary data", "consolidated financial statements",
          "financial statements"],
    "9A": ["controls and procedures"],
    "16": ["form 10-k summary"],
}  # fmt: skip


def _title_candidate(block: Block) -> tuple[str, str] | None:
    if block.kind != "text" or len(block.text) > 120 or not (block.bold or block.text.isupper()):
        return None
    t = _norm_title(block.text)
    for code, aliases in TITLE_ALIASES.items():
        for alias in aliases:
            # "Management's Discussion and Analysis of Financial Condition ..." matches by
            # prefix; one-word titles ("Business", "Properties") must match exactly.
            if t == alias or (len(alias.split()) >= 3 and t.startswith(alias)):
                return code, ITEM_TITLES[code]
    return None


def _assign_items(blocks: list[Block]) -> dict[str, str]:
    candidates = [(i, c) for i, b in enumerate(blocks) if (c := _item_candidate(b))]
    in_order = True
    if len({code for _, (code, _) in candidates}) < 2:
        candidates = [(i, c) for i, b in enumerate(blocks) if (c := _title_candidate(b))]
        in_order = False
    # Text that follows each candidate before the next candidate.
    best: dict[str, tuple[int, int, str]] = {}
    for n, (i, (code, title)) in enumerate(candidates):
        end = candidates[n + 1][0] if n + 1 < len(candidates) else len(blocks)
        size = sum(len(b.text) for b in blocks[i + 1 : end])
        if code not in best or size > best[code][1]:
            best[code] = (i, size, title)

    starts = sorted((i, code) for code, (i, _, _) in best.items())
    # Items must appear in document order; drop starts that would go backwards.
    order = list(ITEM_TITLES)
    kept: list[tuple[int, str]] = []
    for i, code in starts:
        if in_order and kept and order.index(code) < order.index(kept[-1][1]):
            continue
        kept.append((i, code))

    current, heading = "front", ""
    start_at = {i: code for i, code in kept}
    for i, block in enumerate(blocks):
        if i in start_at:
            current, heading = start_at[i], ""
            block.item = current
            continue
        block.item = current
        is_subheading = block.kind == "text" and block.bold and len(block.text) < 160
        if is_subheading and not block.text[-1:].isdigit():
            heading = block.text
        block.heading = heading
    return {code: best[code][2] for _, code in kept}


EXHIBIT_13 = "EX-13"


def _walk(raw_html: bytes, first_page: int) -> _Walker:
    doc = lxml_html.fromstring(raw_html)
    body = doc.find(".//body")
    walker = _Walker(first_page)
    walker.walk(body if body is not None else doc)
    return walker


def parse_10k(raw_html: bytes, exhibits: list[bytes] | tuple[bytes, ...] = ()) -> ParsedFiling:
    """Parse a 10-K's primary document, plus any Exhibit 13 it incorporates by reference.

    Exhibit pages continue the primary document's numbering, and exhibit blocks are filed
    under the pseudo-item "EX-13" (the annual report has no Item headings of its own).
    """
    walker = _walk(raw_html, 1)
    blocks = _drop_page_furniture(walker.blocks)
    items = _assign_items(blocks)
    n_pages = walker.page
    for raw in exhibits:
        ex = _walk(raw, n_pages + 1)
        ex_blocks = _drop_page_furniture(ex.blocks)
        heading = ""
        for b in ex_blocks:
            b.item = EXHIBIT_13
            if b.kind == "text" and b.bold and len(b.text) < 160 and not b.text[-1:].isdigit():
                heading = b.text
            b.heading = heading
        blocks.extend(ex_blocks)
        items[EXHIBIT_13] = ITEM_TITLES[EXHIBIT_13]
        n_pages = ex.page
    return ParsedFiling(blocks=blocks, n_pages=n_pages, items=items)


PAGE_NUMBER_RE = re.compile(r"^(page\s*)?[-–]?\s*([0-9]{1,3}|[ivxlc]{1,6})\s*[-–]?$", re.I)
TOC_LINK_RE = re.compile(r"^(table of contents|index)$", re.I)
TOC_PREFIX_RE = re.compile(r"^table of contents\s+", re.I)
DIGITS_RE = re.compile(r"\d+")
RUNNING_MIN_PAGES = 5


def _drop_page_furniture(blocks: list[Block]) -> list[Block]:
    """Remove text that is printed on every page rather than written once.

    * bare page numbers and "Table of Contents" back-links;
    * running footers whose number changes page to page ("2025 FORM 10-K 23", "MD&A 18"):
      short first/last-on-page lines that differ only in their digits across many pages;
    * running headers ("TABLE OF CONTENTS RISK FACTORS"): the same short first/last line on
      many pages, kept only where it first appears, since that is the real heading.
    """
    for b in blocks:
        if b.kind == "text":
            b.text = TOC_PREFIX_RE.sub("", b.text)
    blocks = [
        b for b in blocks
        if not (b.kind == "text" and (PAGE_NUMBER_RE.match(b.text) or TOC_LINK_RE.match(b.text)))
    ]  # fmt: skip

    edge: set[int] = set()  # first and last block on each page
    for i, b in enumerate(blocks):
        if i == 0 or blocks[i - 1].page != b.page:
            edge.add(i)
        if i == len(blocks) - 1 or blocks[i + 1].page != b.page:
            edge.add(i)
    pages_by_text: dict[str, set[int]] = {}
    texts_by_pattern: dict[str, set[str]] = {}
    for i in edge:
        b = blocks[i]
        if b.kind == "text" and len(b.text) <= 80:
            pages_by_text.setdefault(b.text, set()).add(b.page)
            texts_by_pattern.setdefault(DIGITS_RE.sub("#", b.text), set()).add(b.text)

    numbered_footers = {
        text for texts in texts_by_pattern.values()
        if len(texts) >= RUNNING_MIN_PAGES for text in texts
    }  # fmt: skip
    running = {t for t, pages in pages_by_text.items() if len(pages) >= RUNNING_MIN_PAGES}
    out, seen = [], set()
    for i, b in enumerate(blocks):
        if i in edge and b.text in numbered_footers:
            continue
        if i in edge and b.text in running:
            if b.text in seen:
                continue
            seen.add(b.text)
        out.append(b)
    return out
