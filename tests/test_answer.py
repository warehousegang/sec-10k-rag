from tenk.answer import ABSTAIN, Answerer, text_fragment_url
from tenk.llm import LLM, cost_usd
from tenk.retrieval.base import Hit


def _hit(i: int, text: str, rerank: float = 3.0) -> Hit:
    h = Hit(i, rerank, "KO", "Coca-Cola Co", 2025, "acc", "7", "Results", 40, 40, "text", text,
            "https://www.sec.gov/Archives/edgar/data/21344/ko-20251231.htm")
    h.debug["rerank"] = rerank
    return h


def _response(blocks):
    return {"content": blocks, "usage": {"input_tokens": 10, "output_tokens": 5},
            "stop_reason": "end_turn"}


def test_citations_become_numbered_markers_with_exact_quotes():
    hits = [_hit(1, "Net revenues grew 3% to $47.1 billion."), _hit(2, "We employ 69,700 people.")]
    response = _response([
        {"type": "text", "text": "Revenue rose 3% to $47.1 billion", "citations": [
            {"type": "char_location", "document_index": 0, "cited_text": "Net revenues grew 3% to $47.1 billion."}]},
        {"type": "text", "text": ", and it had 69,700 employees", "citations": [
            {"type": "char_location", "document_index": 1, "cited_text": "We employ 69,700 people."}]},
        {"type": "text", "text": "."},
    ])
    a = Answerer()._parse("q", response, hits)
    assert a.text == "Revenue rose 3% to $47.1 billion[1], and it had 69,700 employees[2]."
    assert [c.chunk_id for c in a.citations] == [1, 2]
    assert a.citations[1].cited_text == "We employ 69,700 people."
    assert not a.abstained
    assert [len(s["citations"]) for s in a.segments] == [1, 1, 0]


def test_repeated_citation_reuses_its_number():
    hits = [_hit(1, "A fact.")]
    cite = {"type": "char_location", "document_index": 0, "cited_text": "A fact."}
    a = Answerer()._parse("q", _response([
        {"type": "text", "text": "One", "citations": [cite]},
        {"type": "text", "text": " two", "citations": [cite]},
    ]), hits)
    assert a.text == "One[1] two[1]" and len(a.citations) == 1


def test_model_abstention_is_detected():
    a = Answerer()._parse("q", _response([{"type": "text", "text": ABSTAIN}]), [_hit(1, "x")])
    assert a.abstained and a.abstain_reason == "model"


def test_weak_retrieval_abstains_without_calling_the_model():
    a = Answerer(min_rerank=0.0).answer("q", [_hit(1, "x", rerank=-4.0)])
    assert a.abstained and a.abstain_reason == "weak_retrieval" and a.llm.calls == 0


def test_text_fragment_links_highlight_the_quote():
    url = "https://www.sec.gov/x.htm"
    assert text_fragment_url(url, "We employ 69,700 people.") == (
        "https://www.sec.gov/x.htm#:~:text=We%20employ%2069%2C700%20people."
    )
    long = "Net revenues grew 3% to $47.1 billion in 2025, driven by pricing and mix."
    assert text_fragment_url(url, long).endswith(
        "#:~:text=Net%20revenues%20grew%203%25,by%20pricing%20and%20mix."
    )


def test_llm_cache_replays_without_the_api(tmp_path):
    llm = LLM(cache_path=tmp_path / "c.sqlite")
    calls = []

    class Fake:
        class messages:  # noqa: N801
            @staticmethod
            def create(**body):
                calls.append(body)

                class R:
                    def to_dict(self):
                        return _response([{"type": "text", "text": "{}"}])

                return R()

    llm._client = Fake()
    body = {"model": "claude-haiku-5-5", "max_tokens": 10, "messages": []}
    _, first = llm.create(**body)
    _, second = llm.create(**body)
    assert len(calls) == 1 and first.cached == 0 and second.cached == 1
    assert second.cost_usd == 0 and first.cost_usd == cost_usd("claude-haiku-5-5", {
        "input_tokens": 10, "output_tokens": 5})
