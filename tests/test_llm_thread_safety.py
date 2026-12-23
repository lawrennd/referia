"""CIP-002B: LLMManager and CostTracker are safe under pooled populate calls."""

from __future__ import annotations

import threading
import time

import pytest

import referia.util.llm as llm
from referia.util.llm import CostTracker, LLMBudgetError, LLMManager

THREADS = 8


def _run_threads(target, n=THREADS):
    """Release ``n`` threads together; return their results and exceptions."""
    barrier = threading.Barrier(n)
    results: list = [None] * n
    errors: list = [None] * n

    def worker(i):
        barrier.wait()
        try:
            results[i] = target(i)
        except Exception as exc:  # noqa: BLE001 - collected for the assertions
            errors[i] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results, errors


def _manager(config=None):
    mgr = LLMManager.__new__(LLMManager)
    mgr.config = config or {"api_keys": {"openai": "k", "anthropic": "k"}}
    mgr.providers = {}
    mgr._client_lock = threading.Lock()
    return mgr


@pytest.fixture
def counting_clients(monkeypatch):
    """Replace the provider client classes with slow, counting fakes."""
    built = []

    def make(name):
        class Client:
            def __init__(self, model=None, api_key=None):
                time.sleep(0.05)  # widen the check-then-create window
                built.append((name, model))

        return Client

    monkeypatch.setattr(llm, "ChatOpenAI", make("openai"))
    monkeypatch.setattr(llm, "ChatAnthropic", make("anthropic"))
    return built


def test_concurrent_get_client_builds_one_client(counting_clients):
    mgr = _manager()
    results, errors = _run_threads(lambda i: mgr.get_client("openai", "gpt-4o-mini"))
    assert errors == [None] * THREADS
    assert counting_clients == [("openai", "gpt-4o-mini")]
    assert len({id(c) for c in results}) == 1


def test_get_client_keeps_providers_and_models_separate(counting_clients):
    mgr = _manager()
    wanted = [
        ("openai", "gpt-4o-mini"),
        ("openai", "gpt-4o"),
        ("anthropic", "claude-3-haiku-20240307"),
    ]
    results, errors = _run_threads(lambda i: mgr.get_client(*wanted[i % 3]))
    assert errors == [None] * THREADS
    assert sorted(counting_clients) == sorted(wanted)
    assert len(mgr.providers) == 3


def test_failed_client_build_is_not_cached(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    mgr = _manager(config={"api_keys": {}})
    with pytest.raises(llm.LLMConfigError):
        mgr.get_client("openai", "gpt-4o-mini")
    assert mgr.providers == {}
    # The lock is released after the failure, so a later call can still run.
    with pytest.raises(llm.LLMConfigError):
        mgr.get_client("openai", "gpt-4o-mini")


def test_concurrent_log_call_loses_nothing():
    tracker = CostTracker()
    per_thread = 200

    def work(i):
        for _ in range(per_thread):
            tracker.log_call("gpt-4o-mini", 1000, 500)

    _, errors = _run_threads(work)
    assert errors == [None] * THREADS
    n = THREADS * per_thread
    assert len(tracker.calls) == n
    assert tracker.total_tokens == n * 1500
    expected = n * (1000 / 1e6 * 0.15 + 500 / 1e6 * 0.60)
    assert tracker.total_cost == pytest.approx(expected)
    summary = tracker.get_summary()
    assert summary["total_calls"] == n


def test_budget_is_enforced_atomically(monkeypatch):
    # Each call costs $0.15; a $0.50 budget admits exactly three.
    class SlowLogger:
        """Widen the window between updating the total and checking it."""

        def info(self, *args, **kwargs):
            time.sleep(0.01)

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    monkeypatch.setattr(llm, "logger", SlowLogger())
    tracker = CostTracker(budget_per_run=0.50)
    n = 20

    def work(i):
        return tracker.log_call("gpt-4o-mini", 1_000_000, 0)

    results, errors = _run_threads(work, n=n)
    failed = [e for e in errors if e is not None]
    assert all(isinstance(e, LLMBudgetError) for e in failed)
    assert len(failed) == n - 3
    assert sum(r is not None for r in results) == 3


def test_get_llm_manager_singleton_under_threads(monkeypatch):
    built = []

    class FakeManager:
        def __init__(self, config=None):
            time.sleep(0.05)
            built.append(self)

    monkeypatch.setattr(llm, "LLMManager", FakeManager)
    llm.reset_llm_manager()
    try:
        results, errors = _run_threads(lambda i: llm.get_llm_manager())
        assert errors == [None] * THREADS
        assert len(built) == 1
        assert len({id(r) for r in results}) == 1
    finally:
        llm.reset_llm_manager()
