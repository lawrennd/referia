"""LLM replies report their source and model version (CIP-0030 task 1).

A stub client stands in for the provider; no test makes a network call.
"""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from lynguine.assess.compute import ComputePlan

from referia.assess.compute import Compute, ReferiaComputeOutcome
from referia.util import llm as llm_mod
from referia.util.llm import LLMManager, LLMReply, collect_llm_replies

pytestmark = pytest.mark.skipif(
    not (llm_mod.LANGCHAIN_AVAILABLE and llm_mod.DISKCACHE_AVAILABLE),
    reason="LLM dependencies not installed",
)


class _StubClient:
    def __init__(self, text="stub reply", metadata=None):
        self.text = text
        self.metadata = {"model_name": "gpt-4o-mini-2024-07-18"} if metadata is None else metadata
        self.calls = 0

    def invoke(self, messages, **kwargs):
        self.calls += 1
        return SimpleNamespace(content=self.text, response_metadata=self.metadata)


def _manager(tmp_path, client, cache=True):
    mgr = LLMManager(
        {
            "api_keys": {"openai": "test-key"},
            "cache_enabled": cache,
            "cache_dir": str(tmp_path / "llm_cache"),
        }
    )
    mgr.get_client = lambda provider, model: client
    return mgr


def test_new_reply_reports_source_and_version(tmp_path):
    mgr = _manager(tmp_path, _StubClient())
    reply = mgr.call_reply(prompt="hello", model="gpt-4o-mini")
    assert reply == LLMReply(
        text="stub reply",
        reply_source="new",
        model="gpt-4o-mini",
        model_version="gpt-4o-mini-2024-07-18",
    )


def test_cached_reply_keeps_stored_version(tmp_path):
    client = _StubClient()
    mgr = _manager(tmp_path, client)
    mgr.call_reply(prompt="hello", model="gpt-4o-mini")
    reply = mgr.call_reply(prompt="hello", model="gpt-4o-mini")
    assert client.calls == 1
    assert reply.reply_source == "cache"
    assert reply.model_version == "gpt-4o-mini-2024-07-18"
    assert reply.text == "stub reply"


def test_old_string_cache_entry_reports_unknown_version(tmp_path):
    client = _StubClient()
    mgr = _manager(tmp_path, client)
    messages = [llm_mod.HumanMessage(content="hello")]
    key = mgr._make_cache_key(messages, "gpt-4o-mini", temperature=0.7)
    mgr.cache.set(key, "old reply")
    reply = mgr.call_reply(prompt="hello", model="gpt-4o-mini")
    assert client.calls == 0
    assert reply == LLMReply("old reply", "cache", "gpt-4o-mini", "unknown")


def test_anthropic_metadata_key(tmp_path):
    client = _StubClient(metadata={"model": "claude-3-haiku-20240307"})
    mgr = _manager(tmp_path, client, cache=False)
    reply = mgr.call_reply(prompt="hi", model="claude-3-haiku")
    assert reply.model_version == "claude-3-haiku-20240307"


def test_missing_metadata_reports_unknown(tmp_path):
    client = _StubClient(metadata={})
    mgr = _manager(tmp_path, client, cache=False)
    assert mgr.call_reply(prompt="hi", model="gpt-4o-mini").model_version == "unknown"


def test_call_still_returns_text(tmp_path):
    mgr = _manager(tmp_path, _StubClient(), cache=False)
    assert mgr.call(prompt="hi", model="gpt-4o-mini") == "stub reply"


def test_collector_gathers_replies_and_nests(tmp_path):
    mgr = _manager(tmp_path, _StubClient())
    mgr.call(prompt="outside", model="gpt-4o-mini")
    with collect_llm_replies() as outer:
        mgr.call(prompt="one", model="gpt-4o-mini")
        with collect_llm_replies() as inner:
            mgr.call(prompt="one", model="gpt-4o-mini")
        mgr.call(prompt="two", model="gpt-4o-mini")
    assert [r.reply_source for r in outer] == ["new", "new"]
    assert [r.reply_source for r in inner] == ["cache"]


def _plan(fn, **kwargs):
    return ComputePlan(
        index="row1",
        function_name="stub",
        callable_fn=fn,
        kwargs=kwargs,
        columns=["out"],
        multi_output=False,
        refresh=True,
        mode="replace",
        separator="\n",
        missing_vals=[],
        force_write=False,
        on_error="raise",
        memo_key=None,
        pending_digest=None,
        needs_context=False,
        effect="external",
        parallel_safe=True,
    )


def _compute():
    return Compute.__new__(Compute)


def test_compute_call_attaches_replies(tmp_path):
    mgr = _manager(tmp_path, _StubClient(), cache=False)
    outcome = _compute().call(_plan(lambda text: mgr.call(prompt=text, model="gpt-4o-mini"), text="x"))
    assert isinstance(outcome, ReferiaComputeOutcome)
    assert outcome.ok and outcome.value == "stub reply"
    assert [r.reply_source for r in outcome.llm_replies] == ["new"]


def test_compute_call_without_llm_has_no_replies():
    outcome = _compute().call(_plan(lambda: 3))
    assert outcome.ok and outcome.value == 3
    assert outcome.llm_replies == ()


def test_failed_compute_keeps_replies_made_before_error(tmp_path):
    mgr = _manager(tmp_path, _StubClient(), cache=False)

    def fn():
        mgr.call(prompt="a", model="gpt-4o-mini")
        raise ValueError("parse failed")

    outcome = _compute().call(_plan(fn))
    assert not outcome.ok
    assert isinstance(outcome.error, ValueError)
    assert len(outcome.llm_replies) == 1


def test_pooled_calls_get_only_their_own_reply(tmp_path):
    mgr = _manager(tmp_path, _StubClient(), cache=False)
    compute = _compute()
    plans = [
        _plan(lambda text: mgr.call(prompt=text, model="gpt-4o-mini"), text=f"p{i}")
        for i in range(8)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(compute.call, plans))
    assert all(len(o.llm_replies) == 1 for o in outcomes)
