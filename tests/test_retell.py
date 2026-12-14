import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from tenk import realtime
from tenk.api import main
from tenk.config import Settings

RKEY = "key_retell_secret"
AGENT = "agent_123"
IP = "203.0.113.9"
OK_BODY = {
    "call_id": "call_1",
    "access_token": "tok_abc",
    "agent_id": AGENT,
    "call_status": "registered",
    "ice_servers": [{"urls": "stun:stun.example.com"}],
    "expires_at": 1_800_000_060,
}


def _settings(**kw) -> Settings:
    base = {
        "retell_api_key": RKEY,
        "retell_agent_id": AGENT,
        "voice_retell_enabled": True,
        "openai_api_key": "sk-openai",
        "voice_realtime_enabled": True,
    }
    return Settings(_env_file=None, **{**base, **kw})


class Env:
    def __init__(self, monkeypatch, handler=None, **settings):
        self.requests: list[httpx.Request] = []
        self._handler = handler or (lambda r: httpx.Response(200, json=OK_BODY))

        def wrapped(request):
            self.requests.append(request)
            return self._handler(request)

        sessions = realtime.VoiceSessions(
            _settings(**settings), transport=httpx.MockTransport(wrapped)
        )
        monkeypatch.setattr(main, "voice_sessions", sessions)
        self.client = TestClient(main.app)

    def post(self, ip=IP):
        return self.client.post("/api/voice/session", headers={"X-Real-IP": ip})


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(main.settings, "client_ip_header", "X-Real-IP")
    return lambda handler=None, **s: Env(monkeypatch, handler, **s)


def test_settings_defaults_and_env_names(monkeypatch):
    s = Settings(_env_file=None)
    assert s.retell_api_key.get_secret_value() == ""
    assert s.retell_agent_id == ""
    assert s.voice_retell_enabled is False
    monkeypatch.setenv("TENK_RETELL_API_KEY", "k")
    monkeypatch.setenv("TENK_RETELL_AGENT_ID", "a")
    s = Settings(_env_file=None)
    assert s.retell_api_key.get_secret_value() == "k"
    assert s.retell_agent_id == "a"


def test_retell_enabled_returns_retell_session(env):
    e = env()
    r = e.post()
    assert r.status_code == 200
    assert r.json() == {
        "mode": "retell",
        "access_token": "tok_abc",
        "call_id": "call_1",
        "ice_servers": OK_BODY["ice_servers"],
        "expires_at": 1_800_000_060,
        "max_seconds": 120,
    }
    (req,) = e.requests
    assert str(req.url) == "https://api.retellai.com/v3/create-web-call"
    assert req.method == "POST"
    assert req.headers["authorization"] == f"Bearer {RKEY}"
    assert json.loads(req.content) == {"agent_id": AGENT}


def test_response_has_no_key_or_agent_id(env):
    text = env().post().text
    assert RKEY not in text
    assert AGENT not in text


def test_max_seconds_follows_setting(env):
    assert env(voice_max_seconds=30).post().json()["max_seconds"] == 30


@pytest.mark.parametrize(
    "kw",
    [
        {"voice_retell_enabled": False},
        {"retell_api_key": ""},
        {"retell_agent_id": ""},
    ],
)
def test_not_fully_configured_falls_through_to_openai(env, kw):
    def handler(request):
        assert request.url.host == "api.openai.com"
        return httpx.Response(200, json={"value": "ek", "expires_at": 1})

    assert env(handler, **kw).post().json()["mode"] == "realtime"


def test_not_configured_and_no_openai_is_browser(env):
    e = env(voice_retell_enabled=False, voice_realtime_enabled=False)
    assert e.post().json() == {"mode": "browser"}
    assert e.requests == []


def test_per_ip_cap_is_limit(env):
    e = env(voice_sessions_per_ip_per_day=1)
    assert e.post().json()["mode"] == "retell"
    assert e.post().json() == {"mode": "browser", "reason": "limit"}
    assert e.post(ip="198.51.100.1").json()["mode"] == "retell"
    assert len(e.requests) == 2


def test_daily_cap_is_limit(env):
    e = env(voice_sessions_per_day=1)
    assert e.post().json()["mode"] == "retell"
    assert e.post(ip="198.51.100.1").json() == {"mode": "browser", "reason": "limit"}
    assert len(e.requests) == 1


@pytest.mark.parametrize("status", [400, 401, 500])
def test_retell_error_is_unavailable_and_logged_without_body(env, caplog, status):
    e = env(lambda r: httpx.Response(status, json={"error": "boom-body-detail"}))
    with caplog.at_level(logging.DEBUG):
        r = e.post()
    assert r.json() == {"mode": "browser", "reason": "unavailable"}
    assert "boom-body-detail" not in caplog.text
    assert RKEY not in caplog.text
    assert str(status) in caplog.text


def test_timeout_is_unavailable(env, caplog):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with caplog.at_level(logging.DEBUG):
        r = env(handler).post()
    assert r.json() == {"mode": "browser", "reason": "unavailable"}
    assert RKEY not in caplog.text


def test_malformed_success_body_is_unavailable(env):
    r = env(lambda r: httpx.Response(200, json={"nope": 1})).post()
    assert r.json() == {"mode": "browser", "reason": "unavailable"}
