import json
import logging

import pytest
from fastapi.testclient import TestClient

from tenk.answer import Answer, Citation, DeclineNote
from tenk.api import main
from tenk.guard import BudgetExceeded, RateLimiter
from tenk.llm import CallStats
from tenk.retrieval.pipeline import Trace

Q = "How many people does Coca-Cola employ?"


def _citation(n: int = 1) -> Citation:
    return Citation(n, 7, "KO", 2025, "1", 12, "We employ 69,700 people.", "https://sec.gov/x")


class FakeAnswerer:
    abstain = False
    error: Exception | None = None
    seen_variants: list[str] = []

    def answer(self, q, hits):
        if self.error:
            raise self.error
        if self.abstain:
            return Answer(q, "I can't tell.", True, "model", [], llm=CallStats())
        return Answer(
            q,
            "Coca-Cola employs about 69,700 people [1]. Most work abroad.",
            False,
            None,
            [_citation()],
            llm=CallStats(),
        )

    def explain_decline(self, q, answer, hits, coverage):
        return DeclineNote("Not covered.")


@pytest.fixture
def client(monkeypatch):
    calls: list[str] = []

    def fake_retrieve(q, variant, k):
        calls.append(variant)
        return [], Trace(), False

    FakeAnswerer.abstain = False
    FakeAnswerer.error = None
    monkeypatch.setattr(main, "_retrieve", fake_retrieve)
    monkeypatch.setattr(main, "Answerer", FakeAnswerer)
    monkeypatch.setattr(main, "limiter", RateLimiter({}))
    monkeypatch.setattr(main, "voice_limiter", RateLimiter({86400: 20}))
    monkeypatch.setattr(main, "suggestions", lambda q, n=3: ["Try this question?"])
    c = TestClient(main.app)
    c.variants = calls
    return c


def test_happy_path_shape(client):
    r = client.post("/api/voice/ask", json={"question": f"  {Q}  "})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "spoken", "text", "abstained", "citations", "suggestions", "latency_ms", "cost_usd",
    }  # fmt: skip
    assert body["abstained"] is False
    assert body["citations"] == [
        {
            "n": 1,
            "ticker": "KO",
            "fiscal_year": 2025,
            "item": "1",
            "page": 12,
            "url": "https://sec.gov/x",
        }  # fmt: skip
    ]
    assert "[1]" not in body["spoken"]
    assert body["spoken"].endswith("The sources are on screen.")
    assert "[1]" in body["text"]
    assert client.variants == [main.DEFAULT_VARIANT]


def test_abstained_speaks_decline_with_suggestion(client):
    FakeAnswerer.abstain = True
    body = client.post("/api/voice/ask", json={"question": Q}).json()
    assert body["abstained"] is True
    assert body["spoken"] == (
        "I couldn't find that in the filings I have. You could ask: Try this question?"
    )
    assert body["suggestions"] == ["Try this question?"]


def test_logs_voice_channel(client, caplog):
    with caplog.at_level(logging.INFO, logger="tenk.queries"):
        main.log.propagate = True
        try:
            client.post("/api/voice/ask", json={"question": Q})
        finally:
            main.log.propagate = False
    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "tenk.queries"]
    assert records and records[-1]["channel"] == "voice"


@pytest.mark.parametrize("question", ["hi", "  hi  ", "x" * 301, "   "])
def test_bad_length_is_422(client, question):
    assert client.post("/api/voice/ask", json={"question": question}).status_code == 422


def test_21st_voice_question_is_429_but_answer_still_works(client):
    for _ in range(20):
        assert client.post("/api/voice/ask", json={"question": Q}).status_code == 200
    r = client.post("/api/voice/ask", json={"question": Q})
    assert r.status_code == 429
    assert r.json() == {
        "spoken": "You've asked a lot today. Try again tomorrow, or type your question instead."
    }
    assert int(r.headers["Retry-After"]) > 0
    assert client.get("/api/answer", params={"q": Q}).status_code == 200


def test_voice_limit_zero_turns_off(client, monkeypatch):
    monkeypatch.setattr(main, "voice_limiter", RateLimiter({86400: 0}))
    for _ in range(25):
        assert client.post("/api/voice/ask", json={"question": Q}).status_code == 200


def test_shared_limiter_applies(client, monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter({60: 1}))
    assert client.post("/api/voice/ask", json={"question": Q}).status_code == 200
    r = client.post("/api/voice/ask", json={"question": Q})
    assert r.status_code == 429
    assert "spoken" in r.json() and "Retry-After" in r.headers


def test_over_budget_is_503_spoken(client):
    FakeAnswerer.error = BudgetExceeded()
    r = client.post("/api/voice/ask", json={"question": Q})
    assert r.status_code == 503
    spoken = r.json()["spoken"]
    assert "UTC" not in spoken and "midnight, London time" in spoken


def test_busy_is_503(client):
    FakeAnswerer.error = main.Busy()
    r = client.post("/api/voice/ask", json={"question": Q})
    assert r.status_code == 503
    assert r.json() == {"spoken": main.BUSY}


def test_unexpected_error_leaks_nothing(client):
    FakeAnswerer.error = RuntimeError("anthropic key sk-secret failed")
    r = client.post("/api/voice/ask", json={"question": Q})
    assert r.status_code == 500
    assert "sk-secret" not in r.text and "Traceback" not in r.text
    assert set(r.json()) == {"spoken"}
