"""Edge-case tests for CIP-002D runner helpers, run lock, and web run guards."""

from __future__ import annotations

import json
import os
import pathlib
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

import referia.assess.runner as runner
from referia.assess.runner import (
    RUN_LOCK_FILENAME,
    RUN_MARKER_FILENAME,
    RUN_RUNTIME_DIRNAME,
    RUN_STATUS_FILENAME,
    RunAlreadyActiveError,
    _nested_key_filled,
    _populate_button_target,
    _populate_input_nonempty,
    _stage_identifiers_for_config,
    _with_forced_refresh,
    acquire_run_lock,
    bump_run_marker,
    clear_refresh_if,
    compute_output_fields,
    count_filled_target,
    flush_after_populate_batch,
    is_stage_unfinished_in_run,
    pid_is_alive,
    plan_populate_button,
    populate_compute_effects,
    read_active_run_lock,
    read_run_marker_token,
    read_run_status,
    refresh_if_checked,
    refresh_ticked_indices,
    run_populate_all_rows,
    run_populate_step_batch,
    unfilled_working,
)


class FakeReviewer:
    """In-memory reviewer exposing the surface the runner relies on."""

    def __init__(
        self,
        df: pd.DataFrame,
        *,
        store: bool = True,
        start_index=None,
        fail_get=(),
        fail_set_index=(),
        fail_rows=(),
        fail_get_index: bool = False,
        fail_set_value: bool = False,
        fail_save: bool = False,
    ):
        self.df = df.copy()
        self._idx = start_index
        self._data = SimpleNamespace(_d={"f": self.df}) if store else None
        self.fail_get = set(fail_get)
        self.fail_set_index = set(fail_set_index)
        self.fail_rows = set(fail_rows)
        self.fail_get_index = fail_get_index
        self.fail_set_value = fail_set_value
        self.fail_save = fail_save
        self.saves = 0

    def index_list(self):
        return list(self.df.index)

    def get_index(self):
        if self.fail_get_index:
            raise RuntimeError("no index")
        return self._idx

    def set_index(self, idx):
        if idx in self.fail_set_index:
            raise RuntimeError(f"cannot select {idx}")
        self._idx = idx

    def get_value(self, col):
        if col in self.fail_get or (self._idx, col) in self.fail_get:
            raise KeyError(col)
        return self.df.at[self._idx, col]

    def set_value(self, col, value):
        if self.fail_set_value:
            raise RuntimeError("read-only")
        self.df.at[self._idx, col] = value

    def run_populate(self, _spec):
        if self._idx in self.fail_rows:
            raise RuntimeError(f"boom {self._idx}")
        self.df.at[self._idx, "out"] = "done"

    def run_populate_batch(self, indices, _spec, concurrency=1):
        return {i: RuntimeError(f"boom {i}") for i in indices if i in self.fail_rows}

    def save_flows(self):
        if self.fail_save:
            raise RuntimeError("disk full")
        self.saves += 1


def _btn(**extra_args):
    args = {"target": "out", "compute": {"field": "out", "function": "f"}}
    args.update(extra_args)
    return {"type": "PopulateButton", "field": "_b", "args": args}


def _df(out, inp=None):
    idx = [f"r{i}" for i in range(len(out))]
    data = {"out": out, "inp": inp if inp is not None else ["a"] * len(out)}
    return pd.DataFrame(data, index=idx, dtype=object)


class _Loc:
    def __init__(self, data):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]


class _UnreindexableSeries:
    def __init__(self, data):
        self.loc = _Loc(data)

    def reindex(self, _idx):
        raise RuntimeError("no reindex")


class _BrokenColumnsFrame:
    @property
    def columns(self):
        raise RuntimeError("broken frame")


class _Frame:
    def __init__(self, column, series):
        self.columns = [column]
        self._series = series

    def __getitem__(self, _key):
        return self._series


def _reviewer_with_bad_series(column, data, **kw):
    rev = FakeReviewer(_df([None]), **kw)
    rev._data = SimpleNamespace(
        _d={
            "broken": _BrokenColumnsFrame(),
            "f": _Frame(column, _UnreindexableSeries(data)),
        }
    )
    return rev


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class TestPureHelpers:
    def test_target_from_list_compute_field(self):
        spec = {"field": "btn", "args": {"compute": {"field": ["a", "c"]}}}
        assert _populate_button_target(spec) == "btn"
        assert _populate_button_target({"args": {"compute": {"field": ["a"]}}}) == "a"

    def test_nested_key_filled_variants(self):
        assert _nested_key_filled({"k": 1}, "k") is True
        assert _nested_key_filled([1], "k") is False

    def test_input_nonempty_tolerates_uncomparable_values(self):
        class Weird:
            def __ne__(self, _other):
                raise TypeError("uncomparable")

        assert _populate_input_nonempty(Weird()) is True

    def test_compute_output_fields_dedupes_and_defaults(self):
        spec = [{"field": ["a", "_"]}, {"field": "a"}, "junk"]
        assert compute_output_fields(spec, "t") == ["a"]
        assert compute_output_fields(None, "t") == ["t"]

    def test_with_forced_refresh_list_and_passthrough(self):
        assert _with_forced_refresh([{"a": 1}, "x"]) == [{"a": 1, "refresh": True}, "x"]
        assert _with_forced_refresh("x") == "x"


# ---------------------------------------------------------------------------
# Row-selection helpers with misbehaving reviewers/series
# ---------------------------------------------------------------------------


class TestRowSelectionFallbacks:
    def test_count_filled_target_degenerate_inputs(self):
        rev = FakeReviewer(_df(["x"]))
        assert count_filled_target(rev, "out", []) == 0
        assert count_filled_target(rev, "", ["r0"]) is None

    def test_count_filled_target_falls_back_to_loc(self):
        rev = _reviewer_with_bad_series("out", {"r0": "x"})
        assert count_filled_target(rev, "out", ["r0", "missing"]) == 1

    def test_unfilled_working_unavailable_series(self):
        rev = _reviewer_with_bad_series("out", {"r0": "x"})
        assert unfilled_working(rev, "out", ["r0"]) is None
        assert unfilled_working(rev, "zz", ["r0"]) is None

    def test_refresh_if_checked_and_clear_tolerate_errors(self):
        rev = FakeReviewer(_df(["x"]), start_index="r0", fail_get={"tick"})
        assert refresh_if_checked(rev, _btn()) is False
        assert refresh_if_checked(rev, _btn(refresh_if="tick")) is False
        rev.fail_set_value = True
        clear_refresh_if(rev, _btn(refresh_if="tick"))

    def test_refresh_ticked_indices_falls_back_to_row_walk(self):
        rev = _reviewer_with_bad_series(
            "tick", {}, fail_set_index={"r1"}
        )
        rev.df = pd.DataFrame({"tick": [True, True]}, index=["r0", "r1"])
        assert refresh_ticked_indices(rev, _btn(refresh_if="tick"), ["r0", "r1"]) == {
            "r0"
        }

    def test_flush_failure_without_handler_returns_false(self):
        rev = FakeReviewer(_df(["x"]), fail_save=True)
        assert flush_after_populate_batch(rev, "out") is False

    def test_compute_effects_from_registry(self):
        rev = FakeReviewer(_df(["x"]))
        rev._data._compute = SimpleNamespace(
            _compute_functions_list=lambda _data: [
                {"name": "f", "effect": "local"},
                "junk",
            ]
        )
        assert populate_compute_effects(rev, None) == set()
        spec = [{"function": "f"}, {"function": ""}, {"function": "llm_x"}]
        assert populate_compute_effects(rev, spec) == {"local", "external"}


# ---------------------------------------------------------------------------
# Planner and batch runner edge cases
# ---------------------------------------------------------------------------


class TestPlannerEdgeCases:
    def test_plan_without_compute_spec(self):
        rev = FakeReviewer(_df([None]))
        plan = plan_populate_button(rev, "_b", {"args": {"target": "out"}})
        assert (plan.n_total, plan.n_to_run) == (0, 0)

    def test_plan_row_walk_without_store(self):
        rev = FakeReviewer(
            _df(["x", None, None]),
            store=False,
            start_index="SAVED",
            fail_get={("r1", "inp"), ("r2", "out")},
            fail_set_index={"SAVED"},
        )
        plan = plan_populate_button(rev, "_b", _btn(skip_empty="inp"))
        assert plan.n_skipped_filled == 1
        assert plan.indices_to_run == ["r2"]

    def test_plan_get_index_failure_and_seen_rows(self):
        rev = FakeReviewer(_df([None, None]), fail_get_index=True)
        plan = plan_populate_button(
            rev, "_b", _btn(), force_refresh=True, overwrite_seen={"r0"}
        )
        assert plan.n_skipped_filled == 1
        assert plan.indices_to_run == ["r1"]


class TestBatchRunnerEdgeCases:
    def test_missing_compute_spec(self):
        rev = FakeReviewer(_df([None]))
        spec = {"args": {"target": "out"}}
        assert run_populate_step_batch(rev, "_b", spec).missing_compute_spec
        assert run_populate_all_rows(rev, "_b", spec).missing_compute_spec

    def test_serial_failures_and_unreadable_inputs_without_handlers(self):
        rev = FakeReviewer(
            _df([None, None, None]), fail_get={("r1", "inp")}, fail_rows={"r0"}
        )
        res = run_populate_step_batch(rev, "_b", _btn(skip_empty="inp", batch=0))
        assert (res.n_ok, res.n_fail, res.n_skipped) == (1, 1, 1)
        assert res.populated == ["r2"]

    def test_concurrent_failures_without_handlers(self):
        rev = FakeReviewer(_df([None, None]), fail_rows={"r1"})
        res = run_populate_step_batch(rev, "_b", _btn(concurrency=2))
        assert res.populated == ["r0"]
        assert list(res.failures) == ["r1"]

    def test_all_rows_stops_when_nothing_attempted(self):
        rev = FakeReviewer(_df(["x", "y"]))
        res = run_populate_all_rows(rev, "_b", _btn())
        assert (res.n_attempted, res.n_ok) == (0, 0)


class TestCorpusGrain:
    """``args.grain: corpus`` runs a button once, not once per row."""

    def test_plan_visits_one_row(self):
        rev = FakeReviewer(_df([None, None, None]))
        plan = plan_populate_button(rev, "_b", _btn(grain="corpus"))
        assert plan.n_total == 1
        assert plan.indices_to_run == ["r0"]

    def test_plan_row_grain_unchanged(self):
        rev = FakeReviewer(_df([None, None, None]))
        plan = plan_populate_button(rev, "_b", _btn())
        assert plan.n_total == 3

    def test_run_all_rows_computes_once(self):
        rev = FakeReviewer(_df([None, None, None]))
        res = run_populate_all_rows(rev, "_b", _btn(grain="corpus"))
        assert (res.n_total, res.n_ok) == (1, 1)
        assert rev.df["out"].tolist() == ["done", None, None]

    def test_filled_first_row_is_skipped_without_refresh(self):
        rev = FakeReviewer(_df(["x", None, None]))
        res = run_populate_all_rows(rev, "_b", _btn(grain="corpus"))
        assert res.n_attempted == 0


# ---------------------------------------------------------------------------
# Lock, marker, and status files
# ---------------------------------------------------------------------------


def _rt(root: Path) -> Path:
    d = root.resolve() / RUN_RUNTIME_DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    return d


class TestPidIsAlive:
    def test_invalid_and_nonpositive_pids(self):
        assert pid_is_alive("x") is False
        assert pid_is_alive(0) is False

    @pytest.mark.parametrize(
        "exc, expected", [(PermissionError, True), (OSError, False)]
    )
    def test_kill_errors(self, monkeypatch, exc, expected):
        def _kill(_pid, _sig):
            raise exc()

        monkeypatch.setattr(runner.os, "kill", _kill)
        assert pid_is_alive(12345) is expected


class TestLockFiles:
    def test_corrupt_lock_is_cleaned_up(self, tmp_path: Path):
        lock = _rt(tmp_path) / RUN_LOCK_FILENAME
        lock.write_text("{not json", encoding="utf-8")
        assert read_active_run_lock(tmp_path) is None
        assert not lock.exists()

    def test_cleanup_tolerates_unlink_failure(self, tmp_path: Path, monkeypatch):
        lock = _rt(tmp_path) / RUN_LOCK_FILENAME
        lock.write_text("{not json", encoding="utf-8")

        def _unlink(self, missing_ok=False):
            raise OSError("busy")

        monkeypatch.setattr(pathlib.Path, "unlink", _unlink)
        assert read_active_run_lock(tmp_path) is None

    def test_corrupt_marker_restarts_sequence(self, tmp_path: Path):
        marker = _rt(tmp_path) / RUN_MARKER_FILENAME
        marker.write_text("{not json", encoding="utf-8")
        token = read_run_marker_token(tmp_path)
        assert token is not None and token[0] == 0
        assert bump_run_marker(tmp_path)["seq"] == 1

    def test_marker_token_unreadable_and_unstatable(self, tmp_path: Path, monkeypatch):
        _rt(tmp_path)

        def _raise(self, *a, **k):
            raise OSError("gone")

        monkeypatch.setattr(pathlib.Path, "is_file", lambda self: True)
        monkeypatch.setattr(pathlib.Path, "read_text", _raise)
        monkeypatch.setattr(pathlib.Path, "stat", _raise)
        assert read_run_marker_token(tmp_path) is None

    def test_read_run_status_variants(self, tmp_path: Path):
        assert read_run_status(tmp_path) is None
        status = _rt(tmp_path) / RUN_STATUS_FILENAME
        status.write_text("{not json", encoding="utf-8")
        assert read_run_status(tmp_path) is None
        status.write_text("[1]", encoding="utf-8")
        assert read_run_status(tmp_path) is None


class _UnresolvablePath:
    def expanduser(self):
        return self

    def resolve(self):
        raise OSError("unresolvable")


class TestStageIdentifiers:
    def test_identifier_candidates(self, tmp_path: Path):
        assert _stage_identifiers_for_config(tmp_path, None, "s") == {"s"}
        assert _stage_identifiers_for_config(tmp_path, _UnresolvablePath()) == set()
        assert _stage_identifiers_for_config(tmp_path, tmp_path / "stage.yml") == {
            "stage"
        }
        outside = tmp_path.parent / "elsewhere" / "_referia.yml"
        assert _stage_identifiers_for_config(tmp_path, outside) == {"elsewhere"}

    def test_unfinished_defaults_true_without_planned_stages(self, tmp_path: Path):
        assert is_stage_unfinished_in_run({}, study_root=tmp_path) is True

    def test_unresolvable_config_and_stage_paths(self, tmp_path: Path, monkeypatch):
        lock_info = {"stages": ["s"], "stage_paths": {"s": "/bad/stage"}}
        assert is_stage_unfinished_in_run(
            lock_info,
            study_root=tmp_path,
            stage_id="s",
            config_file=_UnresolvablePath(),
        )

        real_resolve = pathlib.Path.resolve

        def _resolve(self, *a, **k):
            if "bad" in str(self):
                raise OSError("unresolvable")
            return real_resolve(self, *a, **k)

        monkeypatch.setattr(pathlib.Path, "resolve", _resolve)
        assert is_stage_unfinished_in_run(
            lock_info,
            study_root=tmp_path,
            stage_id="s",
            config_file=tmp_path / "s" / "_referia.yml",
        )


class TestRunLockHandle:
    def test_failed_run_records_error_and_release_is_idempotent(self, tmp_path: Path):
        with pytest.raises(ValueError):
            with acquire_run_lock(tmp_path, run_id="r-1") as handle:
                assert handle.info["run_id"] == "r-1"
                raise ValueError("stage exploded")
        status = read_run_status(tmp_path)
        assert status["state"] == "failed"
        assert status["error"] == "stage exploded"
        handle.release()
        assert read_run_status(tmp_path)["state"] == "failed"

    def test_release_removes_corrupt_lock(self, tmp_path: Path):
        handle = acquire_run_lock(tmp_path)
        handle.lock_path.write_text("{not json", encoding="utf-8")
        handle.release()
        assert not handle.lock_path.exists()

    def test_create_race_with_live_winner(self, tmp_path: Path, monkeypatch):
        def _exists(*_a, **_k):
            raise FileExistsError()

        winner = {"run_id": "other", "pid": os.getpid()}
        calls = iter([None, winner])
        monkeypatch.setattr(runner.os, "open", _exists)
        monkeypatch.setattr(
            runner, "read_active_run_lock", lambda *_a, **_k: next(calls)
        )
        with pytest.raises(RunAlreadyActiveError, match="other"):
            acquire_run_lock(tmp_path)

    def test_create_race_exhausts_retries(self, tmp_path: Path, monkeypatch):
        def _exists(*_a, **_k):
            raise FileExistsError()

        monkeypatch.setattr(runner.os, "open", _exists)
        monkeypatch.setattr(runner, "read_active_run_lock", lambda *_a, **_k: None)
        with pytest.raises(RunAlreadyActiveError, match="unknown"):
            acquire_run_lock(tmp_path)


# ---------------------------------------------------------------------------
# Web route helpers
# ---------------------------------------------------------------------------


class TestRouteRunHelpers:
    def test_candidate_roots_skip_blank_and_unresolvable(self, tmp_path: Path, monkeypatch):
        from referia.web.routes import _candidate_study_roots

        state = SimpleNamespace(root="  ", directory=str(tmp_path))
        assert _candidate_study_roots(state) == [tmp_path.resolve()]

        def _resolve(self, *a, **k):
            raise OSError("unresolvable")

        monkeypatch.setattr(pathlib.Path, "resolve", _resolve)
        assert _candidate_study_roots(state) == []

    def test_reviewer_config_file_unresolvable(self, tmp_path: Path, monkeypatch):
        from referia.web.routes import _reviewer_config_file

        rev = SimpleNamespace(
            _directory=str(tmp_path),
            _interface=SimpleNamespace(user_file="_referia.yml"),
        )

        def _resolve(self, *a, **k):
            raise OSError("unresolvable")

        monkeypatch.setattr(pathlib.Path, "resolve", _resolve)
        assert _reviewer_config_file(rev) is None

    def test_single_config_reload_failure_still_returns_reviewer(self, tmp_path: Path):
        from referia.web.routes import _reviewer

        def _fail(**_k):
            raise RuntimeError("reload failed")

        rev = SimpleNamespace(_directory=str(tmp_path), load_flows=_fail)
        bump_run_marker(tmp_path)
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(reviewer=rev)))
        assert _reviewer(request) is rev
        assert not hasattr(rev, "_loaded_run_marker")

    def test_save_guard_reloads_finished_stage(self, tmp_path: Path):
        from referia.web.routes import _save_with_run_guard

        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(root=str(tmp_path)))
        )
        reloads: list[bool] = []
        ok_rev = SimpleNamespace(
            load_flows=lambda **k: reloads.append(k.get("reload")),
            save_flows=lambda: None,
        )

        def _fail(**_k):
            raise RuntimeError("reload failed")

        bad_rev = SimpleNamespace(load_flows=_fail, save_flows=lambda: None)

        with acquire_run_lock(tmp_path, stages=["s"]) as handle:
            handle.mark_stage_saved("s")
            resp_ok = _save_with_run_guard(request, ok_rev, stage_id="s")
            resp_bad = _save_with_run_guard(request, bad_rev, stage_id="s")
            marker = read_run_marker_token(tmp_path)

        assert "Saved" in resp_ok.body.decode()
        assert reloads == [True]
        assert ok_rev._loaded_run_marker == marker
        assert "Saved" not in resp_bad.body.decode()

    def test_root_save_unknown_config_is_404(self, tmp_path: Path):
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        client = TestClient(create_app(root=str(tmp_path)))
        assert client.post("/missing_stage/save").status_code == 404


class TestSmallBranches:
    def test_populate_input_nonempty_rejects_nan(self):
        assert runner._populate_input_nonempty(float("nan")) is False

    def test_unfilled_working_without_column_returns_none(self):
        assert runner.unfilled_working(object(), "", [1, 2]) is None
