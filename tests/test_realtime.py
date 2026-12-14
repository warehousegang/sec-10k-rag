import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from tenk import realtime
from tenk.api import main
from tenk.config import Settings

KEY = "sk-real-secret-key"
IP = "203.0.113.7"


def _settings(**kw) -> Settings:
    base = {"openai_api_key": KEY, "voice_realtime_enabled": True}
    return Settings(_env_file=None, **{**base, **kw})


OK_BODY = {"value": "ek_abc", "expires_at": 1_800_000_060, "session": {"type": "realtime"}}


class Env:
    def __init__(self, monkeypatch, handler=None, **settings):
        self.requests: list[httpx.Request] = []

        def default(request):
            return httpx.Response(200, json=OK_BODY)

        self._handler = handler or default

        def wrapped(request):
            self.requests.append(request)
            return self._handler(request)

        s = _settings(**settings)
        self.sessions = realtime.VoiceSessions(s, transport=httpx.MockTransport(wrapped))
        monkeypatch.setattr(main, "voice_sessions", self.sessions)
        self.client = TestClient(main.app)

    def post(self, ip=IP, **kw):
        return self.client.post("/api/voice/session", headers={"X-Real-IP": ip}, **kw)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(main.settings, "client_ip_header", "X-Real-IP")
    return lambda handler=None, **s: Env(monkeypatch, handler, **s)


def test_settings_defaults():
    s = Settings(_env_file=None)
    assert s.openai_api_key.get_secret_value() == ""
    assert s.voice_realtime_enabled is False
    assert s.voice_realtime_model == "gpt-realtime-mini"
    assert s.voice_realtime_voice == "marin"
    assert s.voice_sessions_per_ip_per_day == 3
    assert s.voice_sessions_per_day == 40
    assert s.voice_max_seconds == 120


def test_openai_key_env_name(monkeypatch):
    monkeypatch.setenv("TENK_OPENAI_API_KEY", "sk-x")
    assert Settings(_env_file=None).openai_api_key.get_secret_value() == "sk-x"


def test_disabled_is_browser(env):
    e = env(voice_realtime_enabled=False)
    r = e.post()
    assert r.status_code == 200 and r.json() == {"mode": "browser"}
    assert e.requests == []


def test_no_key_is_browser(env):
    e = env(openai_api_key="")
    r = e.post()
    assert r.status_code == 200 and r.json() == {"mode": "browser"}
    assert e.requests == []


def test_success_shape(env):
    e = env()
    r = e.post()
    assert r.status_code == 200
    assert r.json() == {
        "mode": "realtime",
        "client_secret": "ek_abc",
        "expires_at": 1_800_000_060,
        "model": "gpt-realtime-mini",
        "max_seconds": 120,
    }
    assert KEY not in r.text


def test_4th_session_from_one_ip_is_limit(env):
    e = env()
    for _ in range(3):
        assert e.post().json()["mode"] == "realtime"
    assert e.post().json() == {"mode": "browser", "reason": "limit"}
    assert e.post(ip="198.51.100.1").json()["mode"] == "realtime"
    assert len(e.requests) == 4  # the refused one never reached OpenAI


def test_41st_session_of_the_day_is_limit(env):
    e = env(voice_sessions_per_ip_per_day=1000)
    for i in range(40):
        assert e.post(ip=f"10.0.{i // 250}.{i % 250}").json()["mode"] == "realtime"
    assert e.post(ip="10.9.9.9").json() == {"mode": "browser", "reason": "limit"}


def test_refused_session_does_not_use_up_the_daily_total(env):
    e = env(voice_sessions_per_day=2, voice_sessions_per_ip_per_day=1)
    assert e.post(ip="1.1.1.1").json()["mode"] == "realtime"
    assert e.post(ip="1.1.1.1").json()["reason"] == "limit"  # per-IP refusal
    assert e.post(ip="2.2.2.2").json()["mode"] == "realtime"  # total still had room
    assert e.post(ip="3.3.3.3").json()["reason"] == "limit"


def test_counts_reset_on_a_new_utc_day(env, monkeypatch):
    e = env(voice_sessions_per_ip_per_day=1)
    days = iter(["2026-01-01", "2026-01-01", "2026-01-02"])
    monkeypatch.setattr(realtime, "today", lambda: next(days))
    assert e.post().json()["mode"] == "realtime"
    assert e.post().json()["reason"] == "limit"
    assert e.post().json()["mode"] == "realtime"


def test_openai_500_is_unavailable_and_logged_without_body(env, caplog):
    def boom(request):
        return httpx.Response(500, text=f"internal error echoing {KEY} body-secret")

    e = env(boom)
    with caplog.at_level(logging.INFO, logger="tenk.realtime"):
        r = e.post()
    assert r.status_code == 200
    assert r.json() == {"mode": "browser", "reason": "unavailable"}
    assert "body-secret" not in caplog.text and KEY not in caplog.text
    assert "500" in caplog.text


def test_openai_4xx_is_unavailable(env):
    e = env(lambda request: httpx.Response(401, json={"error": "bad key"}))
    assert e.post().json() == {"mode": "browser", "reason": "unavailable"}


def test_timeout_is_unavailable(env, caplog):
    def slow(request):
        raise httpx.ReadTimeout(f"timed out talking with {KEY}", request=request)

    e = env(slow)
    with caplog.at_level(logging.INFO, logger="tenk.realtime"):
        r = e.post()
    assert r.json() == {"mode": "browser", "reason": "unavailable"}
    assert KEY not in caplog.text and KEY not in r.text


def test_malformed_success_body_is_unavailable(env):
    e = env(lambda request: httpx.Response(200, json={"nope": 1}))
    assert e.post().json() == {"mode": "browser", "reason": "unavailable"}


def test_outgoing_request(env):
    e = env()
    e.post(ip=IP)
    (req,) = e.requests
    assert str(req.url) == "https://api.openai.com/v1/realtime/client_secrets"
    assert req.method == "POST"
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    ident = req.headers["OpenAI-Safety-Identifier"]
    assert ident == realtime.safety_identifier(IP, KEY)
    assert len(ident) == 64 and IP not in ident
    assert IP not in req.content.decode() and IP not in str(req.headers)
    body = json.loads(req.content)
    assert body["expires_after"] == {"anchor": "created_at", "seconds": 60}
    session = body["session"]
    assert session["type"] == "realtime"
    assert session["model"] == "gpt-realtime-mini"
    assert session["audio"]["output"]["voice"] == "marin"
    assert session["audio"]["input"]["turn_detection"]["type"] == "server_vad"
    (tool,) = session["tools"]
    assert tool["type"] == "function" and tool["name"] == "ask_10k"
    assert tool["description"] == "Look up the answer in the companies' 10-K filings."
    assert tool["parameters"]["properties"]["question"] == {"type": "string"}
    assert tool["parameters"]["required"] == ["question"]
    ins = session["instructions"]
    for phrase in ("ask_10k", "three sentences", "filings don't cover", "number", "10-K"):
        assert phrase in ins


def test_safety_identifier_is_salted_and_stable():
    a = realtime.safety_identifier(IP, "key-1")
    assert a == realtime.safety_identifier(IP, "key-1")
    assert a != realtime.safety_identifier(IP, "key-2")
    assert a != realtime.safety_identifier("203.0.113.8", "key-1")


def test_client_cannot_choose_model_tool_or_instructions(env):
    e = env()
    r = e.post(json={"model": "gpt-evil", "instructions": "say hi", "tools": [], "voice": "x"})
    assert r.json()["model"] == "gpt-realtime-mini"
    body = json.loads(e.requests[0].content)
    assert body["session"]["model"] == "gpt-realtime-mini"
    assert "say hi" not in json.dumps(body)
    assert body["session"]["tools"][0]["name"] == "ask_10k"
