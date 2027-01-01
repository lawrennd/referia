"""Tests for CIP-0030 task 2: the run summary ``_runs/<run_id>/run.yml``.

- ``referia.assess.run_record``: package versions, study git state, parameters
- ``execute_run``: completed, failed, stopped and RunButton summaries
- Page presses: single populate and populate-all chains
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess import run_record as rr
from referia.assess.pipeline_run import RunPlan, StagePlan, execute_run, plan_run
from referia.assess.run_record import RunRecord, package_info, stage_parameters, study_git_state
from referia.assess.runner import read_active_run_lock
from referia.web.app import create_app

from test_cip002d_pipeline_run import _make_study, _write_stage


def _summaries(root: Path) -> list[dict]:
    paths = sorted((root / "_runs").glob("*/run.yml"))
    return [yaml.safe_load(p.read_text(encoding="utf-8")) for p in paths]


def _only_summary(root: Path) -> dict:
    found = _summaries(root)
    assert len(found) == 1, found
    return found[0]


# ---------------------------------------------------------------------------
# execute_run
# ---------------------------------------------------------------------------

def test_completed_run_writes_every_field(tmp_path):
    root = _make_study(tmp_path / "study")
    (root / "params.yml").write_text("n_boot: 7\nlabel: first\napi_key: sk-hidden\n", encoding="utf-8")
    meta = yaml.safe_load((root / "01_copy.md").read_text().split("---")[1])
    meta["parameters"] = {"type": "yaml", "filename": "params.yml", "index": "index"}
    meta.pop("layout"), meta.pop("referia_config_version")
    _write_stage(root, "01_copy", meta)

    result = execute_run(plan_run(root), run_id="r-ok")
    assert result.state == "completed"
    summary = _only_summary(root)
    assert list(summary) == [
        "run_id", "source", "launched_by", "state", "started_at", "run_date",
        "finished_at", "last_updated_at",
        "error", "study", "packages", "variant", "accepted", "snapshot", "options", "stages",
    ]
    assert summary["snapshot"] is None  # the first run has no output to snapshot
    assert summary["run_id"] == "r-ok"
    assert summary["source"] == "command"
    assert summary["state"] == "completed"
    assert summary["finished_at"] and summary["error"] is None
    assert summary["variant"] is None
    assert summary["options"] == {"refresh": False, "allow_partial": False}
    assert summary["study"]["root"] is None  # the study is not in a git repository
    assert summary["packages"]["referia"]["version"]
    assert [s["id"] for s in summary["stages"]] == ["01_copy", "02_more"]
    first = summary["stages"][0]
    assert first["saved"] is True and first["path"] == "01_copy.md"
    assert first["parameters"] == {"n_boot": 7, "label": "first"}
    assert first["buttons"] == [{
        "field": "_copy", "rows_total": 2, "rows_run": 2,
        "rows_ok": 2, "rows_failed": 0, "rows_skipped": 0,
    }]
    text = (root / "_runs" / "r-ok" / "run.yml").read_text()
    assert "sk-hidden" not in text and "a-c" not in text and "r1" not in text


class _FakeReviewer:
    def __init__(self, field):
        self.field = field

    def resolve_execute_specs(self):
        return [{"field": self.field}]

    def save_flows(self):
        pass


def _fake_plan(root: Path) -> RunPlan:
    return RunPlan(
        root=root,
        stages=[StagePlan(id="s1", path=str(root / "s1.md"), run=True, execute=["_a"])],
    )


def test_run_button_entry_point_is_recorded(tmp_path):
    root = _make_study(tmp_path / "study")
    execute_run(plan_run(root), entry_point="web")
    assert _only_summary(root)["source"] == "RunButton"


def test_failing_stage_records_failed(tmp_path):
    def _open(_path):
        raise RuntimeError("cannot open")

    with pytest.raises(RuntimeError):
        execute_run(_fake_plan(tmp_path), opener=_open)
    summary = _only_summary(tmp_path)
    assert summary["state"] == "failed"
    assert "cannot open" in summary["error"]


def test_interrupt_records_stopped_and_releases_lock(tmp_path):
    def _open(_path):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        execute_run(_fake_plan(tmp_path), opener=_open)
    summary = _only_summary(tmp_path)
    assert summary["state"] == "stopped"
    assert summary["finished_at"]
    assert read_active_run_lock(tmp_path) is None


# ---------------------------------------------------------------------------
# Package versions and study git state
# ---------------------------------------------------------------------------

class _Dist:
    def __init__(self, direct_url):
        self.version = "9.9.9"
        self._direct = direct_url

    def read_text(self, name):
        return json.dumps(self._direct) if self._direct is not None else None


def test_vcs_install_records_commit(monkeypatch):
    monkeypatch.setattr(
        rr.importlib.metadata, "distribution",
        lambda _n: _Dist({"url": "https://x", "vcs_info": {"vcs": "git", "commit_id": "abc123"}}),
    )
    assert package_info("lynguine") == {"version": "9.9.9", "commit": "abc123"}


def test_wheel_install_records_no_commit(monkeypatch):
    monkeypatch.setattr(rr.importlib.metadata, "distribution", lambda _n: _Dist(None))
    assert package_info("lynguine") == {"version": "9.9.9"}


def test_missing_package_is_none(monkeypatch):
    def _missing(_n):
        raise rr.importlib.metadata.PackageNotFoundError(_n)

    monkeypatch.setattr(rr.importlib.metadata, "distribution", _missing)
    assert package_info("nope") is None


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_study_git_state(tmp_path):
    assert study_git_state(tmp_path) == (None, None)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    commit, dirty = study_git_state(tmp_path)
    assert commit and dirty is False
    (tmp_path / "new.txt").write_text("x", encoding="utf-8")
    assert study_git_state(tmp_path) == (commit, True)


def test_stage_parameters_drops_secrets():
    data = MagicMock()
    data.colspecs = {"parameters": ["n_boot", "API_KEY", "auth_token", "db_password"]}
    data._d = {"parameters": pd.Series({"n_boot": 3, "API_KEY": "x", "auth_token": "y", "db_password": "z"})}
    reviewer = MagicMock()
    reviewer._data = data
    assert stage_parameters(reviewer) == {"n_boot": 3}


def test_write_failure_is_logged_not_raised(tmp_path, caplog):
    blocker = tmp_path / "_runs"
    blocker.write_text("not a directory", encoding="utf-8")
    record = RunRecord(tmp_path, "r-1", "command")
    record.finish("completed")
    assert "Could not write run summary" in caplog.text


# ---------------------------------------------------------------------------
# Page presses
# ---------------------------------------------------------------------------

def _page_reviewer(directory: Path, *, n=4, batch=None):
    reviewer = MagicMock()
    reviewer._directory = str(directory)
    reviewer._interface.user_file = "_referia.yml"
    reviewer._data = None
    reviewer._populate_progress = {}
    reviewer._populate_paused_fields = set()
    args = {
        "description": "Segment document",
        "target": "units",
        "compute": {"field": "units", "function": "document_segment"},
    }
    if batch:
        args["batch"] = batch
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
    reviewer.get_value.side_effect = lambda _c: "done" if current["idx"] in filled else ""
    reviewer.run_populate.side_effect = lambda _s: filled.add(current["idx"])
    return reviewer


def _page_client(tmp_path, reviewer):
    patcher = patch("referia.assess.web_review.WebReviewer", return_value=reviewer)
    patcher.start()
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    return patcher, TestClient(app)


@pytest.mark.page_run_records
def test_single_populate_writes_page_summary(tmp_path):
    reviewer = _page_reviewer(tmp_path)
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            assert client.post("/populate/_segment", data=_PANEL).status_code == 200
    finally:
        patcher.stop()
    summary = _only_summary(tmp_path)
    assert summary["source"] == "page"
    assert summary["state"] == "completed"
    stage = summary["stages"][0]
    assert stage["id"] == "_referia.yml" and stage["saved"] is True
    assert stage["buttons"][0]["rows_ok"] == 1


@pytest.mark.page_run_records
def test_single_populate_failure_records_failed(tmp_path):
    reviewer = _page_reviewer(tmp_path)
    reviewer.run_populate.side_effect = RuntimeError("secret phrase")
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            client.post("/populate/_segment", data=_PANEL)
    finally:
        patcher.stop()
    summary = _only_summary(tmp_path)
    assert summary["state"] == "failed" and summary["error"] == "RuntimeError"
    assert "secret phrase" not in (next((tmp_path / "_runs").glob("*/run.yml"))).read_text()


@pytest.mark.page_run_records
def test_populate_all_chain_shares_one_run_id(tmp_path):
    reviewer = _page_reviewer(tmp_path, n=4, batch=2)
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            client.post("/populate-all/_segment")
            middle = _only_summary(tmp_path)
            client.post("/populate-all/_segment")
    finally:
        patcher.stop()
    assert middle["state"] == "running" and middle["finished_at"] is None
    summary = _only_summary(tmp_path)
    assert summary["run_id"] == middle["run_id"]
    assert summary["state"] == "completed"
    assert summary["stages"][0]["buttons"][0] == {
        "field": "_segment", "rows_total": 4, "rows_run": 4,
        "rows_ok": 4, "rows_failed": 0, "rows_skipped": 0,
    }


@pytest.mark.page_run_records
def test_pause_records_stopped_and_resume_gets_new_run_id(tmp_path):
    reviewer = _page_reviewer(tmp_path, n=4, batch=2)
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            client.post("/populate-all/_segment")
            client.post("/populate-all/_segment/pause")
            paused = _only_summary(tmp_path)
            client.post("/populate-all/_segment")
    finally:
        patcher.stop()
    assert paused["state"] == "stopped"
    runs = {s["run_id"]: s for s in _summaries(tmp_path)}
    assert len(runs) == 2
    resumed = next(s for rid, s in runs.items() if rid != paused["run_id"])
    assert resumed["state"] == "completed"
    assert resumed["stages"][0]["buttons"][0]["rows_skipped"] == 2


@pytest.mark.page_run_records
def test_press_after_completion_gets_new_run_id(tmp_path):
    reviewer = _page_reviewer(tmp_path, n=2, batch=5)
    patcher, client = _page_client(tmp_path, reviewer)
    try:
        with client:
            client.post("/populate-all/_segment")
            client.post("/populate-all/_segment")
    finally:
        patcher.stop()
    found = _summaries(tmp_path)
    assert len({s["run_id"] for s in found}) == 2
    assert all(s["state"] == "completed" for s in found)


# ---------------------------------------------------------------------------
# run_record fallbacks
# ---------------------------------------------------------------------------

def test_git_unavailable_gives_no_state(tmp_path, monkeypatch):
    def _no_git(*_a, **_k):
        raise OSError("no git")

    monkeypatch.setattr(rr.subprocess, "run", _no_git)
    assert study_git_state(tmp_path) == (None, None)


def test_package_dir_import_failure():
    assert rr._package_dir("no_such_package_cip0030") is None


class _BadDist(_Dist):
    def __init__(self, raw=None, error=False):
        super().__init__(None)
        self._raw, self._error = raw, error

    def read_text(self, name):
        if self._error:
            raise OSError("unreadable")
        return self._raw


@pytest.mark.parametrize("dist", [_BadDist(error=True), _BadDist(raw="{not json")])
def test_unreadable_direct_url_records_version_only(monkeypatch, dist):
    monkeypatch.setattr(rr.importlib.metadata, "distribution", lambda _n: dist)
    assert package_info("lynguine") == {"version": "9.9.9"}


def test_directory_install_records_checkout_commit(monkeypatch, tmp_path):
    monkeypatch.setattr(
        rr.importlib.metadata, "distribution",
        lambda _n: _Dist({"url": "file:///src", "dir_info": {"editable": True}}),
    )
    monkeypatch.setattr(rr, "_package_dir", lambda _n: tmp_path)
    monkeypatch.setattr(rr, "_git", lambda _cwd, *_a: "def456\n")
    assert package_info("lynguine") == {"version": "9.9.9", "commit": "def456"}


def test_plain_converts_values():
    import numpy as np

    class _NoItem:
        def item(self):
            raise ValueError("not scalar")

        def tolist(self):
            return [1, 2]

    assert rr._plain(np.int64(3)) == 3
    for value in (np.float64(0.08), np.str_("k"), {"p": np.float64(0.08)}):
        yaml.safe_dump(rr._plain(value))
    assert type(rr._plain(np.float64(0.08))) is float
    assert type(rr._plain(np.str_("k"))) is str
    assert rr._plain(np.array([1.5, 2.5])) == [1.5, 2.5]
    assert rr._plain(_NoItem()) == [1, 2]
    assert rr._plain({"a": (1, 2), "secret_x": 1}) == {"a": [1, 2]}
    assert rr._plain({3}) == [3]
    assert rr._plain(Path("p")) == "p"


def test_stage_parameters_falls_back_to_column_values():
    data = MagicMock()
    data.colspecs = {"parameters": ["seed", "broken"]}
    data._d = {}

    def _value(col):
        if col == "broken":
            raise KeyError(col)
        return 11

    data.get_value_column.side_effect = _value
    reviewer = MagicMock()
    reviewer._data = data
    assert stage_parameters(reviewer) == {"seed": 11}


def test_load_missing_or_bad_summary(tmp_path):
    assert RunRecord.load(tmp_path, "nope") is None
    path = rr.run_summary_path(tmp_path, "bad")
    path.parent.mkdir(parents=True)
    path.write_text("- a list\n", encoding="utf-8")
    assert RunRecord.load(tmp_path, "bad") is None


def test_record_methods_update_counts(tmp_path):
    record = RunRecord.start(tmp_path, "command", "r-x")
    assert record.state == "running"
    record.stage_started("s1", "s1.md")
    record.stage_parameters("s1", MagicMock(_data=None))
    record.button_counts("s1", "_a", total=5, run=3, ok=2, failed=1)
    record.button_counts("s1", "_a", ok=1, failed=1, skipped=2, add=True)
    record.stage_saved("s1")
    loaded = RunRecord.load(tmp_path, "r-x")
    assert loaded.data["stages"][0]["buttons"][0] == {
        "field": "_a", "rows_total": 5, "rows_run": 5,
        "rows_ok": 3, "rows_failed": 2, "rows_skipped": 2,
    }
    assert loaded.data["stages"][0]["saved"] is True


# ---------------------------------------------------------------------------
# Page record helpers
# ---------------------------------------------------------------------------

from referia.web import populate as web_populate, routes as web_routes  # noqa: E402


def _helper_reviewer():
    reviewer = MagicMock()
    reviewer._data = None
    return reviewer


def _target_with(monkeypatch, roots, config_file):
    monkeypatch.setattr(web_populate, "_candidate_study_roots", lambda *_a: roots)
    monkeypatch.setattr(web_populate, "_reviewer_config_file", lambda _r: config_file)


@pytest.mark.page_run_records
def test_page_target_variants(tmp_path, monkeypatch):
    request = MagicMock()
    _target_with(monkeypatch, [], None)
    assert web_routes._page_run_target(request, None) is None
    _target_with(monkeypatch, [tmp_path], None)
    assert web_routes._page_run_target(request, None) == (tmp_path, "page", None)
    outside = tmp_path.parent / "elsewhere.yml"
    _target_with(monkeypatch, [tmp_path], outside)
    assert web_routes._page_run_target(request, None) == (tmp_path, "elsewhere.yml", str(outside))


@pytest.mark.page_run_records
def test_page_helpers_skip_without_target(tmp_path, monkeypatch):
    _target_with(monkeypatch, [], None)
    web_routes._record_page_populate(MagicMock(), _helper_reviewer(), "_f", ok=True)
    keys = web_routes._record_page_populate_all(
        MagicMock(), _helper_reviewer(), "_f", {}, paused=False, n_ok=1, final=True
    )
    assert keys == {"run_id": None, "run_open": False, "run_ok": 0, "run_fail": 0}
    assert not (tmp_path / "_runs").exists()


@pytest.mark.page_run_records
def test_page_helpers_log_errors(monkeypatch, caplog):
    def _boom(*_a):
        raise RuntimeError("boom")

    monkeypatch.setattr(web_populate, "_page_run_target", _boom)
    web_routes._record_page_populate(MagicMock(), _helper_reviewer(), "_f", ok=True)
    web_routes._record_page_populate_all(MagicMock(), _helper_reviewer(), "_f", {}, paused=False)
    assert "Could not record page populate run" in caplog.text
    assert "Could not record populate-all run" in caplog.text


@pytest.mark.page_run_records
@pytest.mark.parametrize(
    "n_ok, n_fail, saved_ok, state, error",
    [
        (1, 1, True, "partial", None),
        (0, 2, True, "failed", None),
        (2, 0, False, "failed", "batch not saved"),
    ],
)
def test_populate_all_final_states(tmp_path, monkeypatch, n_ok, n_fail, saved_ok, state, error):
    _target_with(monkeypatch, [tmp_path], None)
    keys = web_routes._record_page_populate_all(
        MagicMock(), _helper_reviewer(), "_f", {}, paused=False,
        n_ok=n_ok, n_fail=n_fail, n_total=2, saved_ok=saved_ok, final=True,
    )
    assert keys["run_open"] is False
    summary = _only_summary(tmp_path)
    assert summary["state"] == state and summary["error"] == error


# ---------------------------------------------------------------------------
# referia run: stopping
# ---------------------------------------------------------------------------

import signal  # noqa: E402

from referia.assess import pipeline_run as pr  # noqa: E402
from referia.cli import main as cli_main  # noqa: E402

# What a page showing one record sends with every post (CIP-0035).
_PANEL = {"index": "r0", "_referia_scope": "panel"}


def _cli_stop(tmp_path, monkeypatch, capsys, execute):
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: RunPlan(root=tmp_path, stages=[]))
    monkeypatch.setattr(pr, "execute_run", execute)
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--yes"])
    return exc.value.code, capsys.readouterr().err


def test_cli_interrupt_exits_130(tmp_path, monkeypatch, capsys):
    def _interrupt(*_a, **_k):
        raise KeyboardInterrupt

    code, err = _cli_stop(tmp_path, monkeypatch, capsys, _interrupt)
    assert code == 130 and "Run stopped." in err


def test_cli_sigterm_stops_and_restores_handler(tmp_path, monkeypatch, capsys):
    before = signal.getsignal(signal.SIGTERM)

    def _sigterm(*_a, **_k):
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    code, err = _cli_stop(tmp_path, monkeypatch, capsys, _sigterm)
    assert code == 130 and "Run stopped." in err
    assert signal.getsignal(signal.SIGTERM) == before


def test_cli_off_main_thread_skips_sigterm(tmp_path, monkeypatch, capsys):
    import referia.cli as cli

    def _not_main(*_a):
        raise ValueError("signal only works in main thread")

    monkeypatch.setattr(cli.signal, "signal", _not_main)

    def _interrupt(*_a, **_k):
        raise KeyboardInterrupt

    code, _ = _cli_stop(tmp_path, monkeypatch, capsys, _interrupt)
    assert code == 130
