"""CIP-0033: the LLM cache path stays valid after a working-directory change."""

from __future__ import annotations

import os
import threading

import pytest

from referia.util import llm as llm_mod
from referia.util.llm import LLMManager

pytestmark = pytest.mark.skipif(
    not (llm_mod.LANGCHAIN_AVAILABLE and llm_mod.DISKCACHE_AVAILABLE),
    reason="LLM dependencies not installed",
)


def test_relative_cache_survives_chdir_on_a_worker_thread(tmp_path, monkeypatch):
    """Reproduce the overnight prompt_c failure: relative cache, then chdir.

    Diskcache keeps the directory string it was given. A new thread opens
    SQLite against that string and the current cwd. After populate chdirs
    into a second variant folder, that open raised
    ``OperationalError: unable to open database file``.
    """
    folder_a = tmp_path / "prompt_b"
    folder_b = tmp_path / "prompt_c"
    folder_a.mkdir()
    folder_b.mkdir()

    orig = os.getcwd()
    manager = None
    try:
        monkeypatch.chdir(folder_a)
        manager = LLMManager(
            {
                "api_keys": {"openai": "test-key"},
                "cache_enabled": True,
                "cache_dir": ".llm_cache",
            }
        )
        manager.cache["k"] = "from-b"
        assert os.path.isabs(manager.cache.directory)

        monkeypatch.chdir(folder_b)
        assert not (folder_b / ".llm_cache").exists()

        result: dict = {}

        def worker():
            try:
                result["value"] = manager.cache.get("k")
            except Exception as exc:  # noqa: BLE001 - recorded for the assertion
                result["error"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()

        assert "error" not in result, result.get("error")
        assert result["value"] == "from-b"
        assert not (folder_b / ".llm_cache").exists()
    finally:
        if manager is not None and manager.cache is not None:
            manager.cache.close()
        os.chdir(orig)
