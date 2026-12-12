"""Limits that keep the public demo cheap and responsive.

    RateLimiter   per-client sliding windows (questions per minute and per day)
    Gate          a cap on questions in flight, since reranking is CPU-bound
    Ledger        API spend per UTC day, persisted, checked before every paid call

Everything is in-process and sized for one small server. Behind several replicas the rate
windows would move to Redis; the ledger already lives in SQLite on a volume.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


class BudgetExceeded(RuntimeError):
    """Today's API budget is spent; only cached responses can be served."""


class RateLimiter:
    """Sliding-window limits per key. `limits` maps window seconds to max events."""

    def __init__(self, limits: dict[int, int], clock=time.monotonic):
        self.limits = {w: n for w, n in limits.items() if n > 0}
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> float:
        """Record an event for `key`. Returns 0 if allowed, else seconds until one would be."""
        if not self.limits:
            return 0.0
        now = self._clock()
        longest = max(self.limits)
        with self._lock:
            events = self._events[key]
            while events and events[0] <= now - longest:
                events.popleft()
            for window, limit in self.limits.items():
                recent = [t for t in events if t > now - window]
                if len(recent) >= limit:
                    return recent[0] + window - now
            events.append(now)
            if len(self._events) > 10_000:  # forget idle clients
                for k in [k for k, v in self._events.items() if not v]:
                    del self._events[k]
        return 0.0


class Gate:
    """Cap on concurrent CPU-heavy work. A caller waits up to `timeout` seconds for a slot,
    then gets refused, so a burst queues briefly instead of piling onto the CPU."""

    def __init__(self, size: int, timeout: float = 0.0):
        self._sem = threading.BoundedSemaphore(size)
        self.timeout = timeout

    def try_enter(self) -> bool:
        if self.timeout > 0:
            return self._sem.acquire(timeout=self.timeout)
        return self._sem.acquire(blocking=False)

    def leave(self) -> None:
        self._sem.release()

    @contextmanager
    def slot(self, busy: Exception):
        if not self.try_enter():
            raise busy
        try:
            yield
        finally:
            self.leave()


def today() -> str:
    return datetime.now(UTC).date().isoformat()


class Ledger:
    """API spend per UTC day. `daily_budget_usd` <= 0 means no cap (evaluation runs).

    The check happens before a call and the charge after it, so concurrent calls can
    overshoot the budget by at most (concurrency x one answer), about $0.05.
    """

    def __init__(self, path: Path, daily_budget_usd: float):
        self.budget = daily_budget_usd
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS spend (day TEXT PRIMARY KEY, usd REAL NOT NULL, "
            "calls INTEGER NOT NULL)"
        )
        self._lock = threading.Lock()

    def spent(self, day: str | None = None) -> tuple[float, int]:
        with self._lock:
            row = self._db.execute(
                "SELECT usd, calls FROM spend WHERE day = ?", (day or today(),)
            ).fetchone()
        return (row[0], row[1]) if row else (0.0, 0)

    def check(self) -> None:
        if self.budget > 0 and self.spent()[0] >= self.budget:
            raise BudgetExceeded(f"daily budget of ${self.budget:.2f} reached")

    def charge(self, usd: float) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO spend VALUES (?, ?, 1) ON CONFLICT(day) DO UPDATE SET "
                "usd = usd + excluded.usd, calls = calls + 1",
                (today(), usd),
            )
            self._db.commit()
