import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tenk import retell
from tenk.answer import Answer, Citation, DeclineNote
from tenk.api import main
from tenk.config import Settings
from tenk.guard import BudgetExceeded
from tenk.llm import CallStats
from tenk.retrieval.pipeline import Trace

KEY = "key_retell_secret"
Q = "How many people does Coca-Cola employ?"
URL = "/api/voice/retell/tool"


def sign(body: str, key: str = KEY, ts_ms: int | None = None) -> str:
    ts = str(int(time.time() * 1000) if ts_ms is None else ts_ms)
    d = hmac.new(key.encode(), (body + ts).encode(), hashlib.sha256).hexdigest()
    return f"v={ts},d={d}"


def payload(name="ask_10k", args=None, call_id="call_1") -> str:
    args = {"question": Q} if args is None else args
    return json.dumps({"name": name, "args": args, "call": {"call_id": call_id}})


# --- verify_signature ---


def test_valid_signature_passes():
    now = 1_800_000_000_000
    assert retell.verify_signature("{}", sign("{}", ts_ms=now), KEY, now)


def test_wrong_key_fails():
    now = 1_800_000_000_000
    assert not retell.verify_signature("{}", sign("{}", "other", now), KEY, now)


def test_changed_body_fails():
    now = 1_800_000_000_000
    assert not retell.verify_signature('{"a":1}', sign('{"a": 1}', ts_ms=now), KEY, now)


def test_stale_timestamp_fails_but_five_minutes_passes():
    now = 1_800_000_000_000
    assert not retell.verify_signature("{}", sign("{}", ts_ms=now - 6 * 60_000), KEY, now)
    assert retell.verify_signature("{}", sign("{}", ts_ms=now - 4 * 60_000), KEY, now)


@pytest.mark.parametrize("header", ["", "garbage", "v=1,d=zz", "d=ab,v=1", "v=,d="])
def test_bad_header_format_fails(header):
    assert not retell.verify_signature("{}", header, KEY, 1)


# --- the endpoint ---


class FakeAnswerer:
    abstain = False
    error: Exception | None = None

    def answer(self, q, hits):
        if self.error:
            raise self.error
        if self.abstain:
            return Answer(q, "I can't tell.", True, "model", [], llm=CallStats())
        cite = Citation(1, 7, "KO", 2025, "1", 12, "We employ 69,700.", "https://sec.gov/x")
        return Answer(q, "Coca-Cola employs about 69,700 people [1].", False, None, [cite],
                      llm=CallStats())  # fmt: skip

    def explain_decline(self, q, answer, hits, coverage):
        return DeclineNote("Not covered.")


@pytest.fixture
def client(monkeypatch):
    s = Settings(_env_file=None, retell_api_key=KEY, retell_agent_id="a", voice_retell_enabled=True)
    monkeypatch.setattr(main, "settings", s)
    monkeypatch.setattr(main, "retell_calls", retell.CallQuestions())
    FakeAnswerer.abstain, FakeAnswerer.error = False, None
    monkeypatch.setattr(main, "_retrieve", lambda q, v, k: ([], Trace(), False))
    monkeypatch.setattr(main, "Answerer", FakeAnswerer)
    monkeypatch.setattr(main, "suggestions", lambda q, n=3: [])
    return TestClient(main.app)


def post(client, body, header=None):
    h = {"X-Retell-Signature": sign(body) if header is None else header}
    return client.post(URL, content=body, headers=h)


def test_bad_signature_is_401_with_no_details(client):
    for header in ("", "v=1,d=" + "0" * 64, sign(payload(), "wrong")):
        r = post(client, payload(), header)
        assert r.status_code == 401
        assert r.content == b""


def test_disabled_or_no_key_is_404(client, monkeypatch):
    monkeypatch.setattr(main.settings, "voice_retell_enabled", False)
    assert post(client, payload()).status_code == 404
    monkeypatch.setattr(main.settings, "voice_retell_enabled", True)
    monkeypatch.setattr(main.settings, "retell_api_key", SecretStr(""))
    assert post(client, payload()).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        payload(name="other"),
        payload(args={}),
        payload(args={"question": 5}),
        payload(args={"question": "hi"}),
        payload(args={"question": "x" * 301}),
        "not json",
        "[]",
    ],
)
def test_unsupported_requests_are_400(client, body):
    r = post(client, body)
    assert r.status_code == 400
    assert r.json() == {"error": "unsupported"}


def test_happy_path(client):
    r = post(client, payload())
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"answer", "text", "abstained", "citations"}
    assert body["abstained"] is False
    assert "69,700" in body["answer"]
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
    assert len(r.text) <= 4000


def test_abstained_answer_uses_decline(client):
    FakeAnswerer.abstain = True
    r = post(client, payload())
    assert r.status_code == 200
    assert r.json()["abstained"] is True


def test_logs_channel(client, monkeypatch):
    seen = []
    real = main._log
    monkeypatch.setattr(main, "_log", lambda *a: seen.append(a[-1]) or real(*a))
    post(client, payload())
    assert seen == ["voice-retell"]


def test_ninth_question_in_a_call_gets_limit_answer(client):
    for _ in range(8):
        assert "69,700" in post(client, payload()).json()["answer"]
    r = post(client, payload())
    assert r.status_code == 200
    assert r.json()["answer"] == main.VOICE_LIMIT
    # another call is unaffected
    assert "69,700" in post(client, payload(call_id="call_2")).json()["answer"]


def test_over_budget_is_spoken(client):
    FakeAnswerer.error = BudgetExceeded()
    r = post(client, payload())
    assert r.status_code == 200
    assert r.json()["answer"] == main.VOICE_OVER_BUDGET


def test_busy_is_spoken(client):
    FakeAnswerer.error = main.Busy()
    r = post(client, payload())
    assert r.status_code == 200
    assert r.json()["answer"] == main.VOICE_BUSY


def test_long_answers_are_trimmed_to_4000_chars():
    out = retell.fit_response(
        {
            "answer": "a" * 9000,
            "text": "b" * 9000,
            "abstained": False,
            "citations": [{"url": "u" * 900}] * 6,
        }  # fmt: skip
    )
    assert len(json.dumps(out)) <= 4000
