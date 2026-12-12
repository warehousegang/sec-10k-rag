"""Claude calls, with a response cache and per-call cost accounting.

Every request is keyed by a hash of its full body, so re-running an evaluation replays
stored responses instead of paying for them again, and a changed prompt is a cache miss
by construction. Cost is computed from the token usage the API reports.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import anthropic

from tenk.config import get_settings
from tenk.guard import Ledger

log = logging.getLogger(__name__)

# Cheap steps (scope resolution, grading) and answer generation. See README for why.
FAST_MODEL = "claude-haiku-5-5"
ANSWER_MODEL = "claude-sonnet-5-5"

# Pace of a cached answer replayed as a stream (about 50 words a second).
REPLAY_SECONDS_PER_WORD = 0.02

# USD per million tokens: (input, output, cache read, cache write 5m).
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
}


def cost_usd(model: str, usage: dict) -> float:
    p_in, p_out, p_read, p_write = PRICES[model]
    return (
        usage.get("input_tokens", 0) * p_in
        + usage.get("output_tokens", 0) * p_out
        + (usage.get("cache_read_input_tokens") or 0) * p_read
        + (usage.get("cache_creation_input_tokens") or 0) * p_write
    ) / 1e6


@dataclass
class CallStats:
    """Usage of one call, or the sum over several."""

    calls: int = 0
    cached: int = 0  # served from the local response cache (no API cost)
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    by_model: dict[str, float] = field(default_factory=dict)

    def add(self, other: CallStats) -> None:
        self.calls += other.calls
        self.cached += other.cached
        self.cost_usd += other.cost_usd
        self.latency_ms += other.latency_ms
        for m, c in other.by_model.items():
            self.by_model[m] = self.by_model.get(m, 0.0) + c


def _api_key() -> str | None:
    # Claude Code sessions hold ANTHROPIC_API_KEY back from the commands they run, so the
    # project also reads its own name for the same key.
    return os.environ.get("TENK_ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")


class LLM:
    def __init__(self, cache_path: Path | None = None, offline: bool = False):
        self.offline = offline  # replay cached responses only; a miss is an error
        path = cache_path or get_settings().data_dir / "llm_cache.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, model TEXT, "
            "response TEXT, cost_usd REAL, latency_ms REAL, created REAL)"
        )
        self._lock = threading.Lock()
        self._client: anthropic.Anthropic | None = None
        self.ledger: Ledger | None = None  # the demo server attaches its daily budget here

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            key = _api_key()
            if not key:
                raise RuntimeError("set TENK_ANTHROPIC_API_KEY (or ANTHROPIC_API_KEY)")
            self._client = anthropic.Anthropic(api_key=key)
        return self._client

    @staticmethod
    def _key(body: dict) -> str:
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    def _lookup(self, key: str) -> dict | None:
        with self._lock:
            query = "SELECT response FROM responses WHERE key = ?"
            row = self._db.execute(query, (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _record(self, key: str, model: str, response: dict, start: float) -> tuple[dict, CallStats]:
        """Cache a fresh response (if it finished normally) and return it with its cost."""
        latency_ms = (time.perf_counter() - start) * 1000
        cost = cost_usd(model, response["usage"])
        if self.ledger:
            self.ledger.charge(cost)
        if response.get("stop_reason") not in {"end_turn", "stop_sequence"}:
            log.warning("%s stopped with %s", model, response.get("stop_reason"))
        else:
            with self._lock:
                self._db.execute(
                    "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?, ?, ?)",
                    (key, model, json.dumps(response), cost, latency_ms, time.time()),
                )
                self._db.commit()
        return response, CallStats(calls=1, cost_usd=cost, latency_ms=latency_ms,
                                   by_model={model: cost})  # fmt: skip

    def create(self, **body) -> tuple[dict, CallStats]:
        """messages.create with caching. Returns the response as a dict, and its cost."""
        key = self._key(body)
        cached = self._lookup(key)
        if cached is not None:
            return cached, CallStats(calls=1, cached=1, latency_ms=0.0)
        if self.offline:
            raise LookupError(f"no cached response for this {body['model']} request")
        if self.ledger:
            self.ledger.check()  # raises BudgetExceeded; cached responses are still served
        start = time.perf_counter()
        response = self.client.messages.create(**body).to_dict()
        return self._record(key, body["model"], response, start)

    def stream(self, **body) -> Iterator[tuple[str, Any]]:
        """messages.stream with the same cache as `create`.

        Yields ("text", delta) as text arrives, ("block", content_block) as each block
        completes, then ("done", (response, stats)). A cached response is replayed block by
        block at a reading pace, so the demo looks the same either way; the stats say which.
        """
        key = self._key(body)
        cached = self._lookup(key)
        if cached is not None:
            for block in cached["content"]:
                if block["type"] == "text":
                    for piece in re.findall(r"\S+\s*|\s+", block["text"]):
                        yield "text", piece
                        time.sleep(REPLAY_SECONDS_PER_WORD)
                yield "block", block
            yield "done", (cached, CallStats(calls=1, cached=1))
            return
        if self.offline:
            raise LookupError(f"no cached response for this {body['model']} request")
        if self.ledger:
            self.ledger.check()  # raises BudgetExceeded; cached responses are still served
        start = time.perf_counter()
        with self.client.messages.stream(**body) as stream:
            for event in stream:
                if event.type == "text":
                    yield "text", event.text
                elif event.type == "content_block_stop":
                    yield "block", event.content_block.to_dict()
            response = stream.get_final_message().to_dict()
        yield "done", self._record(key, body["model"], response, start)

    def json(self, *, model: str, system: str, user: str, schema: dict,
             max_tokens: int = 2048, effort: str = "low") -> tuple[dict, CallStats]:  # fmt: skip
        """One structured-output call: returns the parsed JSON object."""
        response, stats = self.create(
            model=model,
            max_tokens=max_tokens,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        text = next(b["text"] for b in response["content"] if b["type"] == "text")
        return json.loads(text), stats


@lru_cache
def get_llm() -> LLM:
    return LLM(offline=os.environ.get("TENK_LLM_OFFLINE") == "1")
