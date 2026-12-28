"""The LLM cache stores JSON and never unpickles an entry (CVE-2025-69872)."""

from __future__ import annotations

import os
import pickle
import sqlite3
from unittest.mock import Mock, patch

import pytest

from referia.util import llm as llm_mod
from referia.util.llm import LLMManager

pytestmark = pytest.mark.skipif(
    not (llm_mod.LANGCHAIN_AVAILABLE and llm_mod.DISKCACHE_AVAILABLE),
    reason="LLM dependencies not installed",
)

MODE_PICKLE = 4


class _MakesDirectory:
    """Create a directory when unpickled, to show that code ran."""

    def __init__(self, path):
        self.path = str(path)

    def __reduce__(self):
        return (os.mkdir, (self.path,))


def _update_rows(manager, assignment, params):
    with sqlite3.connect(os.path.join(manager.cache.directory, "cache.db")) as con:
        changed = con.execute(f"UPDATE Cache SET {assignment}", params).rowcount
    con.close()
    assert changed == 1


@pytest.fixture
def manager(tmp_path):
    manager = LLMManager(
        {
            "api_keys": {"openai": "test-key"},
            "cache_enabled": True,
            "cache_dir": str(tmp_path / "llm_cache"),
        }
    )
    yield manager
    manager.cache.close()


@pytest.mark.parametrize(
    "value",
    [
        {"text": "Caf\u00e9 \u2713", "model_version": "gpt-test"},
        [[0.1, -2.5e-17], [1.0, 3.0]],
        {"text": "long " * 20000 + os.urandom(40000).hex(), "model_version": "m"},
    ],
    ids=["reply", "embeddings", "stored-in-file"],
)
def test_values_round_trip(manager, value):
    manager.cache.set("k", value)
    assert manager.cache.get("k") == value


def test_tampered_pickle_is_a_miss_and_does_not_run(manager, tmp_path):
    marker = tmp_path / "code-ran"
    payload = pickle.dumps(_MakesDirectory(marker))
    manager.cache.set("k", {"text": "good"})
    _update_rows(
        manager, "mode = ?, filename = NULL, value = ?", (MODE_PICKLE, payload)
    )

    assert manager.cache.get("k") is None
    assert not marker.exists()

    # The payload does run when unpickled, so the check above means something.
    pickle.loads(payload)
    assert marker.exists()


def test_tampered_pickle_file_is_a_miss_and_does_not_run(manager, tmp_path):
    marker = tmp_path / "code-ran"
    payload_file = os.path.join(manager.cache.directory, "payload.val")
    with open(payload_file, "wb") as handle:
        pickle.dump(_MakesDirectory(marker), handle)
    manager.cache.set("k", {"text": "good"})
    _update_rows(
        manager, "mode = ?, filename = ?, value = NULL", (MODE_PICKLE, "payload.val")
    )

    assert manager.cache.get("k") is None
    assert not marker.exists()


def test_tampered_pickle_key_does_not_run(manager, tmp_path):
    marker = tmp_path / "code-ran"
    manager.cache.set("k", {"text": "good"})
    _update_rows(manager, "raw = 0, key = ?", (pickle.dumps(_MakesDirectory(marker)),))

    with pytest.raises(OSError, match="unpickle"):
        list(manager.cache)
    assert not marker.exists()


def test_corrupt_entry_is_a_miss(manager):
    manager.cache.set("k", {"text": "good"})
    _update_rows(manager, "value = ?", (b"not compressed JSON",))
    assert manager.cache.get("k") is None


def test_call_replaces_a_tampered_reply(manager, tmp_path):
    marker = tmp_path / "code-ran"
    client = Mock()
    client.invoke.return_value = Mock(content="Fresh reply", response_metadata={})
    with patch.object(llm_mod, "ChatOpenAI", return_value=client):
        manager.call(prompt="Test", model="gpt-4o-mini")
        _update_rows(
            manager,
            "mode = ?, filename = NULL, value = ?",
            (MODE_PICKLE, pickle.dumps(_MakesDirectory(marker))),
        )
        assert manager.call(prompt="Test", model="gpt-4o-mini") == "Fresh reply"
        assert client.invoke.call_count == 2
        assert manager.call(prompt="Test", model="gpt-4o-mini") == "Fresh reply"
        assert client.invoke.call_count == 2
    assert not marker.exists()
