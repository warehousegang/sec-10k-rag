"""Retell web calls for the voice page.

The server asks Retell to register a web call and hands the browser only what it needs to
join: the call's access token, id and ICE servers. The Retell API key and agent ID stay
here. Any failure falls back to browser voice, and the log never carries Retell's body.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime

import httpx

from tenk.config import Settings

log = logging.getLogger("tenk.retell")

CREATE_WEB_CALL_URL = "https://api.retellai.com/v3/create-web-call"
TIMEOUT_SECONDS = 5.0
TOKEN_TTL_SECONDS = 30  # used only if Retell's reply carries no expiry


def enabled(s: Settings) -> bool:
    """Retell is used only when switched on and both the key and the agent ID are set."""
    return bool(
        s.voice_retell_enabled and s.retell_api_key.get_secret_value() and s.retell_agent_id
    )


def create_session(s: Settings, transport: httpx.BaseTransport | None = None) -> dict:
    """Start a Retell web call. The caller has already counted it against the caps."""
    unavailable = {"mode": "browser", "reason": "unavailable"}
    try:
        with httpx.Client(transport=transport, timeout=TIMEOUT_SECONDS) as http:
            resp = http.post(
                CREATE_WEB_CALL_URL,
                json={"agent_id": s.retell_agent_id},
                headers={"Authorization": f"Bearer {s.retell_api_key.get_secret_value()}"},
            )
        if resp.status_code >= 400:
            log.warning("retell call refused: HTTP %d", resp.status_code)
            return unavailable
        data = resp.json()
        token, call_id = data["access_token"], data["call_id"]
        ice_servers = data.get("ice_servers") or []
        expires_at = data.get("expires_at") or int(time.time()) + TOKEN_TTL_SECONDS
    except httpx.HTTPError as e:
        log.warning("retell call request failed: %s", type(e).__name__)
        return unavailable
    except (ValueError, KeyError, TypeError, AttributeError):
        log.warning("retell call response had an unexpected shape")
        return unavailable
    return {
        "mode": "retell",
        "access_token": token,
        "call_id": call_id,
        "ice_servers": ice_servers,
        "expires_at": expires_at,
        "max_seconds": s.voice_max_seconds,
    }


# --- The agent's `ask_10k` custom function (POST /api/voice/retell/tool) ---

SIGNATURE_WINDOW_MS = 5 * 60 * 1000
FUNCTION_NAME = "ask_10k"
MAX_QUESTIONS_PER_CALL = 8
MAX_RESPONSE_CHARS = 4000
_SIGNATURE = re.compile(r"v=(\d{1,16}),d=([0-9a-fA-F]{64})")


def verify_signature(raw_body: str, header: str, api_key: str, now_ms: int) -> bool:
    """Check Retell's `X-Retell-Signature: v=<unix ms>,d=<hex>` against the raw body.

    `d` is the hex HMAC-SHA256, keyed with the API key, of the body followed by `v`.
    """
    m = _SIGNATURE.fullmatch(header or "")
    if not m or not api_key:
        return False
    stamp, digest = m.groups()
    expected = hmac.new(api_key.encode(), (raw_body + stamp).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, digest.lower()):
        return False
    return abs(now_ms - int(stamp)) <= SIGNATURE_WINDOW_MS


def parse_question(raw_body: str) -> tuple[str, str] | None:
    """`(call_id, question)` for a well-formed `ask_10k` call, else None."""
    try:
        body = json.loads(raw_body)
        if body["name"] != FUNCTION_NAME:
            return None
        question, call_id = body["args"]["question"], body["call"]["call_id"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(question, str) or not isinstance(call_id, str) or not call_id:
        return None
    question = question.strip()
    return (call_id, question) if 3 <= len(question) <= 300 else None


class CallQuestions:
    """Questions answered per Retell call, in memory, reset each UTC day."""

    def __init__(self, limit: int = MAX_QUESTIONS_PER_CALL) -> None:
        self.limit = limit
        self._day = ""
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def hit(self, call_id: str) -> bool:
        """Count a question. False when this call is already at its limit."""
        day = datetime.now(UTC).date().isoformat()
        with self._lock:
            if day != self._day:
                self._day, self._counts = day, {}
            if self._counts.get(call_id, 0) >= self.limit:
                return False
            self._counts[call_id] = self._counts.get(call_id, 0) + 1
            return True


def fit_response(payload: dict) -> dict:
    """Trim a tool reply to MAX_RESPONSE_CHARS: long text first, then citations."""
    payload["answer"] = payload["answer"][:1200]
    payload["text"] = payload["text"][:1500]
    while len(json.dumps(payload)) > MAX_RESPONSE_CHARS and payload["citations"]:
        payload["citations"] = payload["citations"][:-1]
    return payload
