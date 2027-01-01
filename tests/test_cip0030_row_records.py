"""Tests for CIP-0030 Part 1: per-stage row records ``_runs/records/<stage>.parquet``.

- ``referia.assess.row_records``: settings, prompt hash, reply source, upsert
- ``Compute.plan`` / ``Compute.apply``: records captured while collecting
- ``execute_run``: records written after a stage saves, never before
- Page presses: single populate (written on Save) and populate-all batches

A stub client stands in for the LLM provider; no test makes a network call.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from lynguine.assess.compute import Compute as LynguineCompute, ComputeOutcome, ComputePlan

from referia.assess import pipeline_run as pr
from referia.assess import row_records as rrec
from referia.assess.compute import Compute, ReferiaComputeOutcome, ReferiaComputePlan
from referia.assess.pipeline_run import RunPlan, StagePlan, execute_run, plan_run
from referia.assess.row_records import (
    RowRecord,
    add_row_record,
    bound_arguments,
    collect_row_records,
    collecting_row_records,
    prompt_hash,
    read_stage_records,
    record_from_plan,
    record_settings,
    reply_source,
    setting_value,
    stage_records_path,
    write_stage_records,
)
from referia.util import llm as llm_mod
from referia.util.llm import LLMManager, LLMReply
from referia.web import populate as web_populate, routes as web_routes
from referia.web.app import create_app

from test_cip002d_pipeline_run import _make_study

needs_llm = pytest.mark.skipif(
    not (llm_mod.LANGCHAIN_AVAILABLE and llm_mod.DISKCACHE_AVAILABLE),
    reason="LLM dependencies not installed",
)

SOURCE_TEXT = "The committee met in March and agreed the secret phrase was 'blue heron'."
PROMPT = "Summarise in one line:\n{text}"


class _StubClient:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages, **kwargs):
        self.calls += 1
        return SimpleNamespace(
            content="a summary",
            response_metadata={"model_name": "gpt-4o-mini-2024-07-18"},
        )


def _manager(tmp_path, client):
    mgr = LLMManager(
        {
            "api_keys": {"openai": "sk-test-key"},
            "cache_enabled": True,
            "cache_dir": str(tmp_path / "llm_cache"),
        }
    )
    mgr.get_client = lambda provider, model: client
    return mgr


def _summariser(mgr):
    def summarise(
        text,
        model="gpt-4o-mini",
        temperature=0.2,
        prompt_variant="short",
        prompt_template=PROMPT,
        api_key=None,
    ):
        return mgr.call(
            prompt=prompt_template.format(text=text), model=model, temperature=temperature
        )

    return summarise


def _plan(fn, *, index="row1", columns=("summary",), record_fn=None, data_args=(), **kwargs):
    return ReferiaComputePlan(
        index=index,
        function_name="summarise",
        callable_fn=lambda **kw: fn(**kw),
        kwargs=kwargs,
        columns=list(columns),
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
        record_fn=record_fn if record_fn is not None else fn,
        data_args=tuple(data_args),
    )


def _compute():
    return Compute.__new__(Compute)


def _record(index="r1", function="f", fields="out", **kw):
    base = dict(
        index=index, function=function, version="1", fields=fields, settings="{}",
        prompt_hash="", finished="2026-12-24T00:00:00Z", reply_source="none",
        model_version="unknown",
    )
    base.update(kw)
    return RowRecord(**base)


# ---------------------------------------------------------------------------
# Records from a stub model
# ---------------------------------------------------------------------------

@needs_llm
def test_stub_model_record_has_settings_prompt_hash_and_no_text(tmp_path):
    mgr = _manager(tmp_path, _StubClient())
    fn = _summariser(mgr)
    plan = _plan(fn, data_args=("text",), text=SOURCE_TEXT, temperature=None, api_key="sk-live")
    outcome = _compute().call(plan)
    assert outcome.ok
    rec = record_from_plan(plan, outcome)
    settings = json.loads(rec.settings)
    assert settings["model"] == "gpt-4o-mini"
    # Omitted (empty) temperature records the function's own default.
    assert settings["temperature"] == 0.2
    assert settings["prompt_variant"] == "short"
    assert rec.prompt_hash.startswith("sha256:")
    assert settings["prompt_template"] == PROMPT
    assert settings["text"].startswith("sha256:")
    assert "api_key" not in settings
    assert rec.reply_source == "new"
    assert rec.model_version == "gpt-4o-mini-2024-07-18"
    assert rec.fields == "summary" and rec.index == "row1"
    blob = json.dumps(rec.__dict__)
    assert "blue heron" not in blob and "sk-live" not in blob and "sk-test-key" not in blob


@needs_llm
def test_cached_reply_records_cache(tmp_path):
    client = _StubClient()
    mgr = _manager(tmp_path, client)
    fn = _summariser(mgr)
    plan = _plan(fn, data_args=("text",), text=SOURCE_TEXT)
    _compute().call(plan)
    outcome = _compute().call(plan)
    assert client.calls == 1
    rec = record_from_plan(plan, outcome)
    assert rec.reply_source == "cache"
    assert rec.model_version == "gpt-4o-mini-2024-07-18"


def test_prompt_variant_changes_prompt_hash():
    a = prompt_hash({"prompt_template": "one {text}"})
    b = prompt_hash({"prompt_template": "two {text}"})
    both = prompt_hash({"prompt_template": "one {text}", "system_prompt": "be brief"})
    assert a and b and both and len({a, b, both}) == 3
    assert prompt_hash({"text": "x"}) == ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def test_bound_arguments_applies_defaults_and_drops_missing():
    def fn(text, temperature=0.2, model="m", **extra):
        return None

    got = bound_arguments(fn, {"text": "x", "temperature": float("nan"), "seed": 3})
    assert got == {"text": "x", "temperature": 0.2, "model": "m", "seed": 3}
    assert bound_arguments(fn, {"text": "x", "model": pd.NA})["model"] == "m"
    assert bound_arguments(fn, {"text": "x", "model": np.float64("nan")})["model"] == "m"
    assert bound_arguments(fn, {"text": "x", "model": ""})["model"] == "m"


def test_bound_arguments_falls_back_to_kwargs():
    assert bound_arguments(len, {"a": 1}) == {"a": 1}

    def fn(a):
        return a

    assert bound_arguments(fn, {"b": 2}) == {"b": 2}


def test_setting_value_shapes():
    assert setting_value("short") == "short"
    assert setting_value("x" * 500).startswith("sha256:")
    assert setting_value({"a": 1}).startswith("sha256:")
    assert setting_value([1, 2]).startswith("sha256:")
    assert setting_value(np.int64(4)) == 4
    assert setting_value(float("nan")) is None
    assert setting_value(1.5) == 1.5
    assert setting_value(True) is True
    assert setting_value(len) is None
    assert setting_value(object()) is None
    assert setting_value({1, object()}).startswith("sha256:")


def test_record_settings_drops_secrets_and_hashes_data_args():
    got = record_settings(
        {"model": "m", "api_key": "sk", "auth_token": "t", "fn": len,
         "x": "a", "missing": None, "opaque": object(), "arr": np.array([1, 2])},
        data_args=("x", "missing", "arr"),
    )
    assert got["model"] == "m"
    assert got["x"].startswith("sha256:") and got["arr"].startswith("sha256:")
    assert got["missing"] is None
    assert "api_key" not in got and "auth_token" not in got
    assert "fn" not in got and "opaque" not in got


def test_reply_source_summary():
    new = LLMReply("t", "new", "m", "v1")
    cache = LLMReply("t", "cache", "m", "v1")
    assert reply_source(()) == ("none", "unknown")
    assert reply_source((cache, new)) == ("new", "v1")
    assert reply_source((cache,)) == ("cache", "v1")
    assert reply_source((SimpleNamespace(reply_source="odd"),))[0] == "unknown"


def test_function_version_known_and_unknown(monkeypatch):
    assert rrec.function_version("no_such_function_cip0030") == "unknown"

    class _Reg:
        def get(self, name):
            return SimpleNamespace(
                spec=SimpleNamespace(version="2.1"),
                primary=lambda: SimpleNamespace(version="1"),
            )

    import vongole.registry as vreg

    monkeypatch.setattr(vreg, "get_registry", lambda: _Reg())
    assert rrec.function_version("anything") == "2.1"

    def _broken():
        raise RuntimeError("registry unavailable")

    monkeypatch.setattr(vreg, "get_registry", _broken)
    assert rrec.function_version("anything") == "unknown"


def test_missing_scalar_numpy_and_other_types():
    assert rrec._is_missing_scalar(np.float32("nan"))
    assert not rrec._is_missing_scalar(np.int32(3))
    assert not rrec._is_missing_scalar(np.datetime64("2026-12-24"))
    assert not rrec._is_missing_scalar(object())


def test_bound_arguments_without_signature():
    class _NoSignature:
        __signature__ = "not a signature"

        def __call__(self, **kw):
            return kw

    assert bound_arguments(_NoSignature(), {"a": 1}) == {"a": 1}


def test_unconvertible_values_still_hash():
    class _BadItem:
        ndim = 0

        def item(self):
            raise ValueError("no scalar")

    bad = _BadItem()
    assert rrec._plain_scalar(bad) is bad
    circular: list = []
    circular.append(circular)
    assert setting_value(circular).startswith("sha256:")
    assert rrec._hash_value(circular).startswith("sha256:")


def test_stage_records_path_is_safe(tmp_path):
    path = stage_records_path(tmp_path, "../a b/c")
    assert path.parent == (tmp_path / "_runs" / "records").resolve()
    assert ".." not in path.name and " " not in path.name


def test_collector_nests_and_ignores_outside():
    add_row_record(_record())
    assert not collecting_row_records()
    with collect_row_records() as outer:
        add_row_record(_record("a"))
        with collect_row_records() as inner:
            add_row_record(_record("b"))
        assert collecting_row_records()
    assert [r.index for r in outer] == ["a"]
    assert [r.index for r in inner] == ["b"]


# ---------------------------------------------------------------------------
# Upsert
# ---------------------------------------------------------------------------

def test_rerun_replaces_only_that_rows_record(tmp_path):
    write_stage_records(tmp_path, "s", [_record("r1", settings='{"t": 1}'), _record("r2")], "run-1")
    write_stage_records(tmp_path, "s", [_record("r1", settings='{"t": 2}')], "run-2")
    df = read_stage_records(tmp_path, "s").set_index("index")
    assert sorted(df.index) == ["r1", "r2"]
    assert df.loc["r1", "settings"] == '{"t": 2}' and df.loc["r1", "run_id"] == "run-2"
    assert df.loc["r2", "run_id"] == "run-1"


def test_same_row_other_compute_is_kept(tmp_path):
    write_stage_records(tmp_path, "s", [_record("r1", function="f")], "run-1")
    write_stage_records(tmp_path, "s", [_record("r1", function="g", fields="other")], "run-2")
    assert len(read_stage_records(tmp_path, "s")) == 2


def test_duplicate_in_one_batch_keeps_last(tmp_path):
    write_stage_records(
        tmp_path, "s", [_record("r1", settings="a"), _record("r1", settings="b")], "run-1"
    )
    df = read_stage_records(tmp_path, "s")
    assert len(df) == 1 and df.iloc[0]["settings"] == "b"


def test_nothing_to_write_and_missing_file(tmp_path):
    assert write_stage_records(tmp_path, "s", [], "run-1") is None
    assert read_stage_records(tmp_path, "s") is None


def test_write_failure_is_logged_not_raised(tmp_path, caplog):
    (tmp_path / "_runs").write_text("not a directory", encoding="utf-8")
    assert write_stage_records(tmp_path, "s", [_record()], "run-1") is None
    assert "Could not write row records" in caplog.text


# ---------------------------------------------------------------------------
# Compute.plan / Compute.apply
# ---------------------------------------------------------------------------

def _base_plan():
    return ComputePlan(
        index="r1", function_name="stub", callable_fn=lambda **kw: None, kwargs={"x": "a"},
        columns=["out"], multi_output=False, refresh=True, mode="replace", separator="\n",
        missing_vals=[], force_write=False, on_error="raise", memo_key=None,
        pending_digest=None, needs_context=False, effect="pure", parallel_safe=True,
    )


def test_plan_adds_record_inputs_only_while_collecting(monkeypatch):
    def stub(x, scale=2):
        return x

    monkeypatch.setattr(LynguineCompute, "plan", lambda self, data, compute: _base_plan())
    compute = _compute()
    compute._compute_functions_list = lambda: [{"name": "stub", "function": stub}]
    spec = {"function": "stub", "row_args": {"x": "src"}, "args": {"scale": 3}}
    assert type(compute.plan(None, spec)) is ComputePlan
    with collect_row_records():
        plan = compute.plan(None, spec)
    assert isinstance(plan, ReferiaComputePlan)
    assert plan.record_fn is stub and plan.data_args == ("x",)
    assert plan.kwargs == {"x": "a"} and plan.columns == ["out"]


@pytest.mark.parametrize(
    ("entry_version", "expected"), [({"version": "3"}, "3"), ({}, "unknown")]
)
def test_record_takes_version_from_registry_entry(monkeypatch, entry_version, expected):
    def stub(x):
        return x

    monkeypatch.setattr(LynguineCompute, "plan", lambda self, data, compute: _base_plan())
    compute = _compute()
    compute._compute_functions_list = lambda: [
        {"name": "stub", "function": stub, **entry_version}
    ]
    with collect_row_records():
        plan = compute.plan(None, {"function": "stub"})
    record = record_from_plan(plan, ReferiaComputeOutcome(ok=True, value=1))
    assert record.version == expected


def test_candidate_version_reaches_the_record(monkeypatch):
    from vongole.candidates import candidate, candidate_compute_entries, clear_candidates
    from vongole.registry import Spec

    clear_candidates()
    try:
        @candidate(
            "stub",
            Spec(inputs={"x": "str"}, outputs={"y": "str"}, effect="pure", version="7"),
            note="record version test",
        )
        def stub(x):
            return {"y": x}

        monkeypatch.setattr(LynguineCompute, "plan", lambda self, data, compute: _base_plan())
        compute = _compute()
        compute._compute_functions_list = candidate_compute_entries
        with collect_row_records():
            plan = compute.plan(None, {"function": "stub"})
        record = record_from_plan(plan, ReferiaComputeOutcome(ok=True, value=1))
    finally:
        clear_candidates()
    assert record.version == "7"


def test_function_version_is_the_bumped_spec_version():
    from vongole.registry import get_registry
    from vongole.seeds import load_seeds

    load_seeds()
    component = get_registry()["llm_extract_phrases"]
    assert component.spec.version != component.primary().version
    assert rrec.function_version("llm_extract_phrases") == component.spec.version


def test_plan_unknown_function_has_no_record_fn(monkeypatch):
    monkeypatch.setattr(LynguineCompute, "plan", lambda self, data, compute: _base_plan())
    compute = _compute()
    compute._compute_functions_list = lambda: []
    with collect_row_records():
        plan = compute.plan(None, {"function": "stub"})
    assert plan.record_fn is None


def test_apply_records_successful_writes_only(monkeypatch):
    monkeypatch.setattr(LynguineCompute, "apply", lambda self, data, plan, outcome: None)
    compute = _compute()
    plan = _base_plan()
    ok = ReferiaComputeOutcome(ok=True, value=1)
    compute.apply(None, plan, ok)
    with collect_row_records() as got:
        compute.apply(None, plan, ok)
        compute.apply(None, plan, ComputeOutcome(ok=False, error=ValueError("x")))
        compute.apply(None, dataclasses.replace(plan, columns=[]), ok)
    assert len(got) == 1
    assert got[0].index == "r1" and got[0].function == "stub" and got[0].fields == "out"


def test_apply_record_failure_is_swallowed(monkeypatch):
    monkeypatch.setattr(LynguineCompute, "apply", lambda self, data, plan, outcome: None)
    monkeypatch.setattr(rrec, "record_from_plan", MagicMock(side_effect=RuntimeError("boom")))
    with collect_row_records() as got:
        _compute().apply(None, _base_plan(), ReferiaComputeOutcome(ok=True, value=1))
    assert got == []


# ---------------------------------------------------------------------------
# Pipeline runs
# ---------------------------------------------------------------------------

def test_pipeline_run_writes_stage_records(tmp_path):
    root = _make_study(tmp_path / "study")
    result = execute_run(plan_run(root), run_id="r-rec")
    assert result.state == "completed"
    df = read_stage_records(root, "01_copy")
    assert df is not None and sorted(df["index"]) == ["r1", "r2"]
    assert set(df["function"]) == {"render_liquid"}
    assert set(df["fields"]) == {"copied"}
    assert set(df["run_id"]) == {"r-rec"}
    settings = json.loads(df.iloc[0]["settings"])
    assert settings["template"] == "{{ x }}-c"
    assert settings["x"].startswith("sha256:")
    assert read_stage_records(root, "02_more") is not None
    text = stage_records_path(root, "01_copy").read_bytes()
    assert b"a-c" not in text


def test_rerun_skipping_filled_rows_keeps_their_records(tmp_path):
    """Rows a rerun skips (already filled) keep the record of the run that made them."""
    root = _make_study(tmp_path / "study")
    execute_run(plan_run(root), run_id="r-1")
    write_stage_records(root, "01_copy", [_record("extra", function="other")], "r-x")
    execute_run(plan_run(root), run_id="r-2")
    df = read_stage_records(root, "01_copy")
    assert set(df.loc[df["function"] == "render_liquid", "run_id"]) == {"r-1"}
    assert (df["index"] == "extra").sum() == 1


class _SaveReviewer:
    def __init__(self, fail_save=False):
        self.fail_save = fail_save

    def resolve_execute_specs(self):
        return [{"field": "_a"}]

    def save_flows(self):
        if self.fail_save:
            raise RuntimeError("disk full")


def _one_stage_plan(root: Path) -> RunPlan:
    return RunPlan(
        root=root,
        stages=[StagePlan(id="s1", path=str(root / "s1.md"), run=True, execute=["_a"])],
    )


def _step(*records, saved_ok=True, target="out"):
    return SimpleNamespace(
        missing_compute_spec=False, n_total=1, n_ok=1, n_fail=0, n_skipped=0,
        failures={}, records=list(records), stopped=False, saved_ok=saved_ok, target=target, cleared=[], kept=[],
    )


def _fake_populate(*_a, on_batch, **_k):
    """One batch whose flush failed, so its record waits for the stage to save."""
    step = _step(_record("r1"), saved_ok=False)
    on_batch(step)
    return step


@pytest.mark.parametrize("fail_save", [False, True])
def test_records_written_only_after_stage_saves(tmp_path, monkeypatch, fail_save):
    monkeypatch.setattr(pr, "run_populate_all_rows", _fake_populate)
    reviewer = _SaveReviewer(fail_save=fail_save)
    if fail_save:
        with pytest.raises(RuntimeError):
            execute_run(_one_stage_plan(tmp_path), opener=lambda _p: reviewer)
        assert read_stage_records(tmp_path, "s1") is None
    else:
        execute_run(_one_stage_plan(tmp_path), opener=lambda _p: reviewer, run_id="r-s")
        df = read_stage_records(tmp_path, "s1")
        assert list(df["index"]) == ["r1"] and list(df["run_id"]) == ["r-s"]


def _batched_study(root: Path, monkeypatch) -> Path:
    """``_make_study`` populating one row per batch."""
    from referia.assess import runner

    monkeypatch.setattr(runner, "populate_batch_size", lambda _spec: 1)
    return _make_study(root)


def _die_after_first_batch(event, _info):
    if event == "batch_finished":
        raise KeyboardInterrupt


def test_run_that_dies_mid_stage_keeps_records_of_saved_rows(tmp_path, monkeypatch):
    root = _batched_study(tmp_path / "study", monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        execute_run(plan_run(root), run_id="r-dead", on_event=_die_after_first_batch)
    saved = pd.read_csv(root / "a.csv").dropna(subset=["copied"])
    df = read_stage_records(root, "01_copy")
    assert list(saved["id"]) == ["r1"]
    assert list(df["index"]) == ["r1"] and list(df["run_id"]) == ["r-dead"]


def test_refresh_that_dies_mid_stage_does_not_leave_old_records_on_new_values(
    tmp_path, monkeypatch
):
    root = _batched_study(tmp_path / "study", monkeypatch)
    execute_run(plan_run(root), run_id="r-1")
    with pytest.raises(KeyboardInterrupt):
        execute_run(plan_run(root, refresh=True), run_id="r-2", on_event=_die_after_first_batch)
    df = read_stage_records(root, "01_copy").set_index("index")
    assert df.loc["r1", "run_id"] == "r-2"
    assert df.loc["r2", "run_id"] == "r-1"


def _run_steps(tmp_path, monkeypatch, reviewer, steps, after_batch):
    """Run one stage whose populate yields *steps*; call *after_batch* after each."""
    def populate(*_a, on_batch, **_k):
        for step in steps:
            on_batch(step)
            after_batch(read_stage_records(tmp_path, "s1"))
        return steps[-1]

    monkeypatch.setattr(pr, "run_populate_all_rows", populate)
    execute_run(_one_stage_plan(tmp_path), opener=lambda _p: reviewer, run_id="r-s")
    return read_stage_records(tmp_path, "s1")


def test_record_waits_when_the_batch_saved_only_cache_fields(tmp_path, monkeypatch):
    """A compute writing a cache and an output field is not saved by a cache flush."""
    reviewer = _SaveReviewer()
    reviewer.save_cache_flows = lambda: None
    reviewer._data = SimpleNamespace(
        get_column_type=lambda col: "cache" if col.startswith("c_") else "output",
        types={"cache": ["cache"]},
        interface={"cache": {}, "output": {}},
    )
    seen = []
    step = _step(
        _record("r1", fields="c_a"),
        _record("r1", fields="c_a, _, c_b"),
        _record("r1", fields="c_a, out"),
        target="c_a",
    )
    final = _run_steps(tmp_path, monkeypatch, reviewer, [step], seen.append)
    assert sorted(seen[0]["fields"]) == ["c_a", "c_a, _, c_b"]
    assert sorted(final["fields"]) == ["c_a", "c_a, _, c_b", "c_a, out"]


def test_record_that_could_not_be_written_is_retried_with_the_next_batch(
    tmp_path, monkeypatch
):
    calls = []

    def flaky(*args):
        calls.append([r.index for r in args[2]])
        return None if len(calls) == 1 else write_stage_records(*args)

    monkeypatch.setattr(pr, "write_stage_records", flaky)
    seen = []
    _run_steps(
        tmp_path, monkeypatch, _SaveReviewer(),
        [_step(_record("r1")), _step(_record("r2"))], seen.append,
    )
    assert seen[0] is None
    assert sorted(seen[1]["index"]) == ["r1", "r2"]
    assert calls == [["r1"], ["r1", "r2"], []]


def test_page_stage_id_matches_pipeline_stage_id(tmp_path):
    root = _make_study(tmp_path / "study")
    ids = [s.id for s in plan_run(root).stages]
    assert [web_routes._records_stage_id(f"{sid}.md") for sid in ids] == ids
    assert web_routes._records_stage_id("_referia.yml") == "_referia"


# ---------------------------------------------------------------------------
# Page presses
# ---------------------------------------------------------------------------

def _page_reviewer(directory: Path, *, n=2, batch=None, concurrency=None, fail=()):
    reviewer = MagicMock()
    reviewer._directory = str(directory)
    reviewer._interface.user_file = "_referia.yml"
    reviewer._data = None
    reviewer._populate_progress = {}
    reviewer._populate_paused_fields = set()
    reviewer._pending_row_records = []
    args = {
        "description": "Segment document",
        "target": "units",
        "compute": {"field": "units", "function": "document_segment"},
    }
    if batch:
        args["batch"] = batch
    if concurrency:
        args["concurrency"] = concurrency
    btn = {"type": "PopulateButton", "field": "_segment", "args": args}
    reviewer.get_widget_specs.return_value = [btn]
    reviewer.get_review_specs.return_value = [btn]
    reviewer.get_display_layout.return_value = ""
    reviewer.get_filter_specs.return_value = []
    reviewer.get_sort_specs.return_value = []
    reviewer.get_filter_state.return_value = {}
    reviewer.get_row_data.return_value = {}
    reviewer.index_list.return_value = [f"r{i}" for i in range(n)]
    reviewer.working_indices.return_value = [f"r{i}" for i in range(n)]
    filled: set = set()
    current = {"idx": None}
    reviewer.set_index.side_effect = lambda idx: current.update(idx=idx)
    reviewer.get_index.side_effect = lambda: current["idx"]
    reviewer.get_value.side_effect = lambda _c: "done" if current["idx"] in filled else ""

    def _populate(_spec):
        idx = current["idx"]
        if idx in fail:
            raise RuntimeError("row failed")
        filled.add(idx)
        add_row_record(_record(str(idx), function="document_segment", fields="units"))

    def _populate_batch(indices, _spec, concurrency=1):
        failures = {}
        for idx in indices:
            add_row_record(_record(str(idx), function="document_segment", fields="units"))
            if idx in fail:
                failures[idx] = RuntimeError("row failed")
            else:
                filled.add(idx)
        return failures

    reviewer.run_populate.side_effect = _populate
    reviewer.run_populate_batch.side_effect = _populate_batch
    return reviewer


def _page_client(tmp_path, reviewer):
    patcher = patch("referia.assess.web_review.WebReviewer", return_value=reviewer)
    patcher.start()
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    return patcher, TestClient(app)


def _post(tmp_path, reviewer, *paths):
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            return [client.post(p) for p in paths]
    finally:
        patcher.stop()


@pytest.mark.page_run_records
def test_single_press_writes_record_on_save(tmp_path):
    reviewer = _page_reviewer(tmp_path)
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            client.post("/populate/_segment")
            assert read_stage_records(tmp_path, "_referia") is None
            client.post("/save")
    finally:
        patcher.stop()
    df = read_stage_records(tmp_path, "_referia")
    assert list(df["function"]) == ["document_segment"]
    assert df.iloc[0]["run_id"]
    assert reviewer._pending_row_records == []


@pytest.mark.page_run_records
def test_single_press_save_failure_keeps_records_pending(tmp_path):
    reviewer = _page_reviewer(tmp_path)
    reviewer.save_flows.side_effect = RuntimeError("disk full")
    _post(tmp_path, reviewer, "/populate/_segment", "/save")
    assert read_stage_records(tmp_path, "_referia") is None
    assert len(reviewer._pending_row_records) == 1


@pytest.mark.page_run_records
def test_populate_all_writes_records_after_flush(tmp_path):
    reviewer = _page_reviewer(tmp_path, n=3)
    _post(tmp_path, reviewer, "/populate-all/_segment")
    df = read_stage_records(tmp_path, "_referia")
    assert sorted(df["index"]) == ["r0", "r1", "r2"]
    assert df["run_id"].nunique() == 1


@pytest.mark.page_run_records
def test_populate_all_flush_failure_writes_no_records(tmp_path):
    reviewer = _page_reviewer(tmp_path, n=2)
    reviewer.save_flows.side_effect = RuntimeError("disk full")
    _post(tmp_path, reviewer, "/populate-all/_segment")
    assert read_stage_records(tmp_path, "_referia") is None


@pytest.mark.page_run_records
@pytest.mark.parametrize("concurrency", [None, 2])
def test_failed_rows_get_no_record(tmp_path, concurrency):
    reviewer = _page_reviewer(tmp_path, n=3, concurrency=concurrency, fail={"r1"})
    _post(tmp_path, reviewer, "/populate-all/_segment")
    df = read_stage_records(tmp_path, "_referia")
    assert sorted(df["index"]) == ["r0", "r2"]


def test_page_press_record_matches_run_record(tmp_path):
    """Pages and runs build records the same way, so the stored rows agree."""
    plan = _plan(lambda x, scale=2: x, x="a")
    rec = record_from_plan(plan, ReferiaComputeOutcome(ok=True, value="a"))
    reviewer = MagicMock()
    reviewer._pending_row_records = []
    with patch.object(web_populate, "_page_run_target", return_value=(tmp_path / "page", "embed.md", None)):
        web_routes._write_page_row_records(None, reviewer, [rec], "page-run")
    write_stage_records(tmp_path / "run", "embed", [rec], "pipe-run")
    page = read_stage_records(tmp_path / "page", "embed").drop(columns="run_id")
    run = read_stage_records(tmp_path / "run", "embed").drop(columns="run_id")
    pd.testing.assert_frame_equal(page, run)


def test_page_record_write_errors_are_logged(tmp_path, caplog):
    reviewer = MagicMock()
    reviewer._pending_row_records = [("r", [_record()])]
    with patch.object(web_populate, "_page_run_target", side_effect=RuntimeError("no root")):
        web_routes._write_page_row_records(None, reviewer)
    assert "Could not write page row records" in caplog.text
    with patch.object(web_populate, "_page_run_target", return_value=None):
        web_routes._write_page_row_records(None, reviewer, [_record()], "r")


def test_queue_ignores_empty_and_replaces_non_list():
    reviewer = SimpleNamespace(_pending_row_records="junk")
    web_routes._queue_page_row_records(reviewer, [], "r")
    assert reviewer._pending_row_records == "junk"
    web_routes._queue_page_row_records(reviewer, [_record()], None)
    assert len(reviewer._pending_row_records) == 1
    assert reviewer._pending_row_records[0][0] == ""


class _FrozenPending:
    """A reviewer whose pending-records attribute cannot be reassigned."""

    def __init__(self, pending):
        object.__setattr__(self, "_pending_row_records", pending)

    def __setattr__(self, name, value):
        raise AttributeError(name)


def test_pending_records_tolerate_read_only_reviewer(tmp_path):
    reviewer = _FrozenPending([])
    web_routes._queue_page_row_records(reviewer, [_record()], "r")
    assert len(reviewer._pending_row_records) == 1
    with patch.object(web_populate, "_page_run_target", return_value=(tmp_path, "embed.md", None)):
        web_routes._write_page_row_records(None, reviewer)
    assert list(read_stage_records(tmp_path, "embed")["index"]) == ["r1"]


def test_record_page_populate_logs_target_failure(caplog):
    with patch.object(web_populate, "_page_run_target", side_effect=RuntimeError("no root")):
        assert web_routes._record_page_populate(None, MagicMock(), "_a", ok=True) is None
    assert "Could not record page populate run" in caplog.text


def test_save_after_run_reload_drops_pending_records(tmp_path):
    """A pipeline run reloaded the page, so records for its earlier presses no longer apply."""
    reviewer = MagicMock()
    reviewer._loaded_run_marker = "old"
    reviewer._pending_row_records = [("page-run", [_record()])]
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with patch.object(web_routes, "_candidate_study_roots", return_value=[tmp_path]), \
            patch.object(web_routes, "read_active_run_lock", return_value={"run_id": "pipe"}), \
            patch.object(web_routes, "is_stage_unfinished_in_run", return_value=False), \
            patch.object(web_routes, "read_run_marker_token", return_value="new"), \
            patch.object(web_populate, "_page_run_target", return_value=(tmp_path, "embed.md", None)):
        resp = web_routes._save_with_run_guard(request, reviewer, config_file=tmp_path / "embed.md")
    assert "Saved" in resp.body.decode()
    reviewer.load_flows.assert_called_once_with(reload=True)
    assert reviewer._pending_row_records == []
    assert read_stage_records(tmp_path, "embed") is None
