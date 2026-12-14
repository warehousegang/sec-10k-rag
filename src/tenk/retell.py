"""Retell web calls for the voice page.

The server asks Retell to register a web call and hands the browser only what it needs to
join: the call's access token, id and ICE servers. The Retell API key and agent ID stay
here. Any failure falls back to browser voice, and the log never carries Retell's body.
"""

from __future__ import annotations

import logging
import time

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
