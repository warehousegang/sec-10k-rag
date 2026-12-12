import threading

import pytest

from tenk.guard import BudgetExceeded, Gate, Ledger, RateLimiter
from tenk.llm import LLM


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_rate_limiter_enforces_each_window_per_client():
    clock = Clock()
    limiter = RateLimiter({60: 2, 3600: 3}, clock=clock)
    assert limiter.hit("a") == 0 and limiter.hit("a") == 0
    assert limiter.hit("a") == pytest.approx(60)  # third within a minute: wait a minute
    assert limiter.hit("b") == 0  # other clients are unaffected
    clock.t += 61
    assert limiter.hit("a") == 0  # minute window freed; hour window now full (3)
    clock.t += 61
    assert limiter.hit("a") == pytest.approx(3600 - 122)
    clock.t += 3600
    assert limiter.hit("a") == 0


def test_rate_limiter_with_zero_limits_is_off():
    limiter = RateLimiter({60: 0, 86400: 0})
    assert all(limiter.hit("a") == 0 for _ in range(100))


def test_gate_refuses_instead_of_queueing():
    gate = Gate(1)
    assert gate.try_enter()
    assert not gate.try_enter()
    gate.leave()
    assert gate.try_enter()


def test_gate_waits_for_a_slot_then_gives_up():
    gate = Gate(1, timeout=0.05)
    with gate.slot(RuntimeError("busy")), pytest.raises(RuntimeError, match="busy"):  # noqa: SIM117
        with gate.slot(RuntimeError("busy")):  # the inner one must fail
            pass
    with gate.slot(RuntimeError("busy")):  # released after the block, even on error
        pass

    gate.try_enter()
    threading.Timer(0.01, gate.leave).start()
    assert gate.try_enter()  # a slot freed within the timeout is taken


def test_ledger_blocks_once_the_daily_budget_is_spent(tmp_path):
    ledger = Ledger(tmp_path / "spend.sqlite", daily_budget_usd=0.05)
    ledger.check()
    ledger.charge(0.03)
    ledger.check()
    ledger.charge(0.03)
    assert ledger.spent() == (pytest.approx(0.06), 2)
    with pytest.raises(BudgetExceeded):
        ledger.check()
    # Persisted: a restart does not reset today's spend.
    assert Ledger(tmp_path / "spend.sqlite", 0.05).spent()[0] == pytest.approx(0.06)
    assert ledger.spent("1999-01-01") == (0.0, 0)


def test_ledger_with_no_budget_never_blocks(tmp_path):
    ledger = Ledger(tmp_path / "spend.sqlite", daily_budget_usd=0)
    ledger.charge(100)
    ledger.check()


def test_llm_over_budget_still_serves_cached_responses(tmp_path):
    llm = LLM(cache_path=tmp_path / "c.sqlite")
    llm.ledger = Ledger(tmp_path / "spend.sqlite", daily_budget_usd=0.01)
    calls = []

    class Fake:
        class messages:  # noqa: N801
            @staticmethod
            def create(**body):
                calls.append(body)

                class R:
                    def to_dict(self):
                        return {
                            "content": [{"type": "text", "text": "{}"}],
                            "usage": {"input_tokens": 10_000, "output_tokens": 0},
                            "stop_reason": "end_turn",
                        }

                return R()

    llm._client = Fake()
    first = {"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []}
    _, stats = llm.create(**first)  # $0.02: charged, now over the $0.01 budget
    assert llm.ledger.spent()[0] == pytest.approx(stats.cost_usd) == pytest.approx(0.02)
    _, replay = llm.create(**first)
    assert replay.cached == 1  # cached answers are free, so still served
    with pytest.raises(BudgetExceeded):
        llm.create(**{**first, "max_tokens": 11})  # a new question is refused
    assert len(calls) == 1
