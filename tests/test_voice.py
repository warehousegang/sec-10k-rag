import pytest

from tenk.voice import to_speech


def say(text: str, **kw) -> str:
    kw.setdefault("abstained", False)
    kw.setdefault("has_citations", False)
    return to_speech(text, **kw)


def words(s: str) -> int:
    return len(s.split())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Revenue was $60.9B.", "Revenue was 60.9 billion dollars."),
        ("Revenue was $60.9 billion.", "Revenue was 60.9 billion dollars."),
        ("Net income was $350M.", "Net income was 350 million dollars."),
        ("Debt was $1.2T.", "Debt was 1.2 trillion dollars."),
        ("Margin grew 12%.", "Margin grew 12 percent."),
        ("FY2025 was strong.", "Fiscal 2025 was strong."),
        ("It grew in FY2025.", "It grew in fiscal 2025."),
        ("It grew in fiscal 2025.", "It grew in fiscal 2025."),
        ("From 2024–2025 sales rose.", "From 2024 to 2025 sales rose."),
        ("From 2024-2025 sales rose.", "From 2024 to 2025 sales rose."),
        ("Sales fell in Q3.", "Sales fell in the third quarter."),
        ("Q3 sales fell.", "The third quarter sales fell."),
        ("Apple vs. Google was close.", "Apple versus Google was close."),
        ("It cost approx. 5 dollars.", "It cost about 5 dollars."),
        ("It opened 1,200 stores in 2024.", "It opened 1,200 stores in 2024."),
    ],
)
def test_number_conversions(text, expected):
    assert say(text) == expected


def test_citation_markers_vanish_without_double_spaces():
    out = say("Revenue rose [2, 5] and costs fell [1].")
    assert out == "Revenue rose and costs fell."
    assert "  " not in out
    assert "[" not in out


def test_markdown_removed():
    text = "# Summary\n\n- **Revenue** rose, see [the filing](https://x.com/a).\n* *Costs* fell."
    out = say(text)
    for ch in "*#[]()":
        assert ch not in out
    assert "http" not in out
    assert "the filing" in out
    assert "  " not in out


def test_five_sentences_gives_three():
    out = say("One is here. Two is here. Three is here. Four is here. Five is here.")
    assert out == "One is here. Two is here. Three is here."


def test_word_cap_cuts_at_sentence_boundary():
    s1 = "Alpha " + " ".join(["alpha"] * 39) + "."
    s2 = "Beta " + " ".join(["beta"] * 39) + "."
    out = say(f"{s1} {s2}")
    assert out == s1


def test_long_single_sentence_cut_at_comma():
    body = ", ".join(f"item{i}" for i in range(10))  # 10 words with commas
    text = body + ", " + " ".join(["filler"] * 110) + "."
    out = say(text)
    assert words(out) <= 70
    assert out.endswith(".")
    assert out == body + "."


def test_long_sentence_not_cut_at_thousands_separator():
    head = " ".join(["word"] * 60)
    text = head + " across 1,200 stores " + " ".join(["tail"] * 60) + "."
    out = say(text)
    assert "1,200" in out
    assert not out.endswith("1.")
    assert words(out) <= 70


def test_long_sentence_comma_inside_number_is_skipped():
    # the only clause comma is early; the last comma before 70 words is in 1,200
    head = "First clause, " + " ".join(["word"] * 55)
    text = head + " across 1,200 stores " + " ".join(["tail"] * 60) + "."
    out = say(text)
    assert out == "First clause."


def test_120_word_sentence_no_comma_still_capped():
    out = say(" ".join(["w"] * 120) + ".")
    assert words(out) <= 70
    assert out.endswith(".")


def test_us_and_inc_do_not_end_sentences():
    out = say("Apple Inc. Reported U.S. sales. Margins grew. Costs fell. Debt rose.")
    assert out == "Apple Inc. Reported U.S. sales. Margins grew. Costs fell."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Apple Inc. vs. Google.", "Apple Inc. versus Google."),
        ("U.S. Q3 sales rose.", "U.S. the third quarter sales rose."),
        ("Sales rose. Q3 was strong.", "Sales rose. The third quarter was strong."),
        ("Q3 was strong.", "The third quarter was strong."),
    ],
)
def test_replacement_capitalized_only_after_real_sentence_end(text, expected):
    assert say(text) == expected


def test_no_etc_and_single_capital_end_sentences():
    out = say("Did revenue fall? No. It rose. Costs fell. Margins grew.")
    assert out == "Did revenue fall? No. It rose."
    out = say("It issued Class A. Then it bought back stock. Done. Extra.")
    assert out == "It issued Class A. Then it bought back stock. Done."
    out = say("It sold phones, tablets, etc. Revenue rose. Costs fell. Debt rose.")
    assert out == "It sold phones, tablets, etc. Revenue rose. Costs fell."


def test_sources_line_when_citations():
    assert say("Revenue rose.", has_citations=True) == "Revenue rose. The sources are on screen."


def test_abstained_without_suggestion():
    out = say("whatever", abstained=True, has_citations=True)
    assert out == "I couldn't find that in the filings I have."


def test_abstained_with_suggestion():
    out = say("x", abstained=True, suggestion="What was Apple's revenue?")
    assert out == (
        "I couldn't find that in the filings I have. You could ask: What was Apple's revenue?"
    )


@pytest.mark.parametrize("text", ["", "   \n ", "[1]"])
def test_empty_answer(text):
    assert say(text) == "Sorry, I don't have an answer for that."
