import pytest

from tenk.voice import to_speech


def speak(text: str, **kw) -> str:
    kw.setdefault("abstained", False)
    kw.setdefault("has_citations", False)
    return to_speech(text, **kw)


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("Revenue was $60.9B.", "Revenue was 60.9 billion dollars."),
        ("Revenue was $60.9 billion.", "Revenue was 60.9 billion dollars."),
        ("Net income was $350M.", "Net income was 350 million dollars."),
        ("Debt reached $1.2T.", "Debt reached 1.2 trillion dollars."),
        ("Margin rose 12%.", "Margin rose 12 percent."),
        ("FY2025 was strong.", "Fiscal 2025 was strong."),
        ("Growth in fiscal 2025 was strong.", "Growth in fiscal 2025 was strong."),
        ("It grew in 2024–2025.", "It grew in 2024 to 2025."),
        ("It grew in 2024-2025.", "It grew in 2024 to 2025."),
        ("Sales fell in Q3.", "Sales fell in the third quarter."),
        ("Q1 was weak.", "The first quarter was weak."),
        ("Cloud vs. retail grew.", "Cloud versus retail grew."),
        ("Costs were approx. flat.", "Costs were about flat."),
        ("It had 1,200 stores in 2024.", "It had 1,200 stores in 2024."),
    ],
)
def test_conversions(written, spoken):
    assert speak(written) == spoken


def test_removes_citation_markers_without_double_spaces():
    out = speak("Revenue grew [1]. Costs fell [2, 5] too. Margins rose [3,4].")
    assert out == "Revenue grew. Costs fell too. Margins rose."
    assert "  " not in out


def test_removes_markdown():
    text = "# Summary\n\n- **Revenue** grew *fast*\n- See [the filing](http://x.com/a) now"
    out = speak(text)
    for junk in ("*", "#", "[", "](", "http", "- "):
        assert junk not in out
    assert "Revenue grew fast." in out
    assert "the filing" in out


def test_five_sentences_become_three():
    text = "One is here. Two is here. Three is here. Four is here. Five is here."
    assert speak(text) == "One is here. Two is here. Three is here."


def test_long_single_sentence_cut_at_comma():
    words = [f"w{i}," if i % 10 == 4 else f"w{i}" for i in range(120)]
    out = speak(" ".join(words) + ".")
    assert out.endswith(".")
    assert not out.endswith(",.")
    assert len(out.split()) <= 70
    assert out.rstrip(".").endswith("w64")  # last comma inside the first 70 words


def test_word_limit_drops_whole_sentences():
    s = " ".join(["word"] * 40) + "."
    out = speak(f"{s} {s} {s}")
    assert out == s[0].upper() + s[1:]


def test_abbreviations_are_not_sentence_ends():
    out = speak("The U.S. market of Apple Inc. grew. Second here. Third here. Fourth here.")
    assert out == "The U.S. market of Apple Inc. grew. Second here. Third here."


def test_sources_line_when_cited():
    assert speak("Revenue grew [1].", has_citations=True) == (
        "Revenue grew. The sources are on screen."
    )


def test_abstained_without_suggestion():
    assert speak("ignored", abstained=True) == "I couldn't find that in the filings I have."


def test_abstained_with_suggestion():
    assert speak("", abstained=True, suggestion="What was Apple's revenue?") == (
        "I couldn't find that in the filings I have. You could ask: What was Apple's revenue?"
    )


@pytest.mark.parametrize("empty", ["", "   \n", "[1]"])
def test_empty_answer(empty):
    assert speak(empty) == "Sorry, I don't have an answer for that."
