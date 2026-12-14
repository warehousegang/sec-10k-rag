"""Short-lived OpenAI Realtime keys for the browser's WebRTC voice.

The browser talks to OpenAI directly, so the server only keeps the real API key secret,
fixes the session's instructions and tool, and refuses sessions over the caps. Counts are
held in memory per UTC day (a restart resets them; the OpenAI project's monthly budget is
the backstop). Any failure falls back to browser voice: the response says so and never
carries OpenAI's body.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import defaultdict

import httpx

from tenk import retell
from tenk.config import Settings
from tenk.guard import today

log = logging.getLogger("tenk.realtime")

CLIENT_SECRETS_URL = "https://api.openai.com/v1/realtime/client_secrets"
KEY_TTL_SECONDS = 60
TIMEOUT_SECONDS = 5.0

INSTRUCTIONS = (
    "You are a voice assistant for questions about companies' 10-K filings. "
    "Answer only from the result of the ask_10k tool: call it for every question, and never "
    "answer from memory. Keep replies under three sentences. If the filings don't cover "
    "something, or the tool returns nothing useful, say so plainly. Never state a number the "
    "tool did not return. Stay on the topic of company filings and politely decline anything else."
)

ASK_TOOL = {
    "type": "function",
    "name": "ask_10k",
    "description": "Look up the answer in the companies' 10-K filings.",
    "parameters": {
        "type": "object",
        "properties": {"question": {"type": "string"}},
        "required": ["question"],
    },
}


def safety_identifier(ip: str, salt: str) -> str:
    """Salted SHA-256 of the client IP: lets OpenAI tell clients apart without seeing the IP."""
    return hashlib.sha256(f"tenk-voice:{salt}:{ip}".encode()).hexdigest()


def session_request(model: str, voice: str) -> dict:
    """The fixed body for POST /v1/realtime/client_secrets. Nothing here comes from the client."""
    return {
        "expires_after": {"anchor": "created_at", "seconds": KEY_TTL_SECONDS},
        "session": {
            "type": "realtime",
            "model": model,
            "instructions": INSTRUCTIONS,
            "audio": {
                "output": {"voice": voice},
                "input": {"turn_detection": {"type": "server_vad"}},
            },
            "tools": [ASK_TOOL],
            "tool_choice": "auto",
        },
    }


class VoiceSessions:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self._lock = threading.Lock()
        self._day = today()
        self._total = 0
        self._per_ip: dict[str, int] = defaultdict(int)

    def _reserve(self, ip: str) -> bool:
        """Count a session against both caps, or refuse without counting it."""
        s = self.settings
        with self._lock:
            if (day := today()) != self._day:
                self._day, self._total = day, 0
                self._per_ip.clear()
            per_ip, total = s.voice_sessions_per_ip_per_day, s.voice_sessions_per_day
            if (per_ip > 0 and self._per_ip[ip] >= per_ip) or (total > 0 and self._total >= total):
                return False
            self._per_ip[ip] += 1
            self._total += 1
            return True

    def create(self, ip: str) -> dict:
        s = self.settings
        if retell.enabled(s):
            if not self._reserve(ip):
                return {"mode": "browser", "reason": "limit"}
            return retell.create_session(s, self._transport)
        key = s.openai_api_key.get_secret_value()
        if not s.voice_realtime_enabled or not key:
            return {"mode": "browser"}
        if not self._reserve(ip):
            return {"mode": "browser", "reason": "limit"}
        unavailable = {"mode": "browser", "reason": "unavailable"}
        try:
            with httpx.Client(transport=self._transport, timeout=TIMEOUT_SECONDS) as http:
                resp = http.post(
                    CLIENT_SECRETS_URL,
                    json=session_request(s.voice_realtime_model, s.voice_realtime_voice),
                    headers={
                        "Authorization": f"Bearer {key}",
                        "OpenAI-Safety-Identifier": safety_identifier(ip, key),
                    },
                )
            if resp.status_code >= 400:
                log.warning("realtime key refused: HTTP %d", resp.status_code)
                return unavailable
            data = resp.json()
            secret, expires_at = data["value"], data["expires_at"]
        except httpx.HTTPError as e:
            log.warning("realtime key request failed: %s", type(e).__name__)
            return unavailable
        except (ValueError, KeyError, TypeError):
            log.warning("realtime key response had an unexpected shape")
            return unavailable
        return {
            "mode": "realtime",
            "client_secret": secret,
            "expires_at": expires_at,
            "model": s.voice_realtime_model,
            "max_seconds": s.voice_max_seconds,
        }
