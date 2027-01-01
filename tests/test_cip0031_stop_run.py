"""Tests for CIP-0031: stop a pipeline run after the current batch, or now.

- Helpers: ``request_run_stop``, ``read_stop_request``, ``stop_run_now``
- Engine: ``execute_run`` honouring a stop between batches and stages
- CLI: ``referia stop`` and the exit code of a stopped ``referia run``
- Web: ``POST /run-pipeline/{name}/stop`` and the status panel's buttons
"""

from __future__ import annotations

import json
import os
import signal

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess import runner
from referia.assess.pipeline_run import STOPPED_AFTER_BATCH, execute_run, plan_run
from referia.assess.run_record import RunRecord
from referia.assess.runner import (
    RunNotActiveError,
    acquire_run_lock,
    read_active_run_lock,
    read_run_status,
    read_stop_request,
    request_run_stop,
    stop_run_now,
)
from referia.cli import main as cli_main
from referia.web import run_routes
from referia.web.app import create_app
from referia.web.page_token import TOKEN_HEADER

from test_cip002d_pipeline_run import (  # noqa: F401
    _FakeProc,
    _button,
    _make_study,
    _run_id,
    _web_study,
    spawned,
)
from test_populate_batch import compute  # noqa: F401


def _batched_study(root, batch=1):
    """``_make_study`` with every PopulateButton running *batch* rows at a time."""
    _make_study(root)
    for name in ("01_copy", "02_more"):
        path = root / f"{name}.md"
        meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])
        for widget in meta["review"]:
            if widget.get("type") == "PopulateButton":
                widget["args"]["batch"] = batch
        path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")
    return root


# ---------------------------------------------------------------------------
# Stop request helpers
# ---------------------------------------------------------------------------

def test_request_needs_an_active_matching_run(tmp_path):
    with pytest.raises(RunNotActiveError):
        request_run_stop(tmp_path)
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        with pytest.raises(RunNotActiveError):
            request_run_stop(tmp_path, run_id="r-other")
        with pytest.raises(ValueError):
            request_run_stop(tmp_path, mode="later")
        req = request_run_stop(tmp_path, source="test")
        assert req["run_id"] == "r-1" and req["mode"] == "after_batch" and req["source"] == "test"
        assert read_stop_request(tmp_path, "r-1")["mode"] == "after_batch"
        assert read_stop_request(tmp_path, "r-other") is None
        assert read_run_status(tmp_path)["stop_requested"]["mode"] == "after_batch"
    finally:
        lock.release(state="stopped")
    assert read_stop_request(tmp_path, "r-1") is None


def test_now_is_not_downgraded(tmp_path):
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        request_run_stop(tmp_path, mode="now")
        assert request_run_stop(tmp_path, mode="after_batch")["mode"] == "now"
    finally:
        lock.release()


def test_stale_request_cleared_when_next_run_starts(tmp_path):
    (tmp_path / ".referia-run").mkdir()
    (tmp_path / ".referia-run" / runner.RUN_STOP_FILENAME).write_text(
        json.dumps({"run_id": "r-2", "mode": "now"})
    )
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-2")
    try:
        assert read_stop_request(tmp_path, "r-2") is None
    finally:
        lock.release()


def test_corrupt_request_is_ignored(tmp_path):
    (tmp_path / ".referia-run").mkdir()
    (tmp_path / ".referia-run" / runner.RUN_STOP_FILENAME).write_text("{not json")
    assert read_stop_request(tmp_path, "r-1") is None


class _TermProc(_FakeProc):
    def __init__(self, returncode=None):
        super().__init__(returncode)
        self.terminated = False

    def terminate(self):
        self.terminated = True


def test_stop_now_terminates_a_given_process(tmp_path):
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        proc = _TermProc()
        assert stop_run_now(tmp_path, run_id="r-1", process=proc) is True
        assert proc.terminated
        assert read_stop_request(tmp_path, "r-1")["mode"] == "now"
        assert stop_run_now(tmp_path, process=_TermProc(returncode=0)) is False
    finally:
        lock.release()


def test_stop_now_signals_the_lock_pid(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(runner.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    assert stop_run_now(tmp_path) is False
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        assert stop_run_now(tmp_path) is True
    finally:
        lock.release()
    assert [s for s in sent if s[1] != 0] == [(os.getpid(), signal.SIGTERM)]


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

def _stop_on_first(event_name, root):
    asked = []

    def _on_event(event, info):
        if event == event_name and not asked:
            asked.append(info)
            request_run_stop(root, source="test")

    return _on_event


def test_stop_after_batch_keeps_finished_rows(tmp_path):
    root = _batched_study(tmp_path / "study")
    result = execute_run(plan_run(root), on_event=_stop_on_first("batch_finished", root), run_id="r-1")

    assert result.state == "stopped" and result.error == STOPPED_AFTER_BATCH
    assert not result.ok
    assert [(s.id, s.n_ok, s.saved) for s in result.stages] == [("01_copy", 1, True)]
    saved = (root / "a.csv").read_text()
    assert "a-c" in saved and "b-c" not in saved
    assert read_active_run_lock(root) is None
    assert read_run_status(root)["state"] == "stopped"
    assert "01_copy" not in (read_run_status(root).get("finished_stages") or [])

    record = RunRecord.load(root, "r-1")
    assert record.data["state"] == "stopped"
    assert record.data["stop"]["mode"] == "after_batch"
    stage = record.data["stages"][0]
    assert stage["id"] == "01_copy" and stage["stopped"] is True
    assert not stage.get("checks")

    again = execute_run(plan_run(root), run_id="r-2")
    assert again.state == "completed"
    assert "b-c" in (root / "a.csv").read_text()
    assert "b-c-m" in (root / "b.csv").read_text()


def test_stop_between_stages(tmp_path):
    root = _make_study(tmp_path / "study")
    result = execute_run(plan_run(root), on_event=_stop_on_first("stage_saved", root))
    assert result.state == "stopped"
    assert [s.id for s in result.stages] == ["01_copy"]
    assert result.stages[0].n_ok == 2
    assert not (root / "b.csv").exists()
    assert read_run_status(root)["finished_stages"] == ["01_copy"]


def test_stop_during_last_button_does_not_finish_stage(tmp_path):
    root = _make_study(tmp_path / "study")
    result = execute_run(plan_run(root), on_event=_stop_on_first("button_finished", root), run_id="r-1")
    assert result.state == "stopped"
    assert [(s.id, s.n_ok, s.saved) for s in result.stages] == [("01_copy", 2, True)]
    assert "b-c" in (root / "a.csv").read_text()
    assert not (root / "b.csv").exists()
    assert "01_copy" not in (read_run_status(root).get("finished_stages") or [])
    stage = RunRecord.load(root, "r-1").data["stages"][0]
    assert stage["stopped"] is True and not stage.get("checks")


def test_stop_between_buttons_skips_the_rest(tmp_path):
    root = _make_study(tmp_path / "study")
    path = root / "01_copy.md"
    meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])
    meta["review"] += [{"type": "Textarea", "field": "echo"}, _button("_echo", "echo", "{{ x }}-e", "src")]
    meta["output"]["columns"].append("echo")
    meta["execute"].append("_echo")
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")

    result = execute_run(plan_run(root), on_event=_stop_on_first("button_finished", root))
    assert result.state == "stopped"
    assert result.stages[0].executed == ["_copy"]
    assert "-e" not in (root / "a.csv").read_text()


def test_stop_now_reports_a_vanished_pid(tmp_path, monkeypatch):
    def _kill(pid, sig):
        if sig:
            raise ProcessLookupError

    monkeypatch.setattr(runner.os, "kill", _kill)
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        assert stop_run_now(tmp_path) is False
    finally:
        lock.release()


def test_status_written_while_stop_pending_shows_it(tmp_path):
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        request_run_stop(tmp_path)
        lock.mark_progress("s1", button_field="_b", rows_ok=1)
        assert read_run_status(tmp_path)["stop_requested"]["mode"] == "after_batch"
    finally:
        lock.release()


def test_interrupt_cancels_queued_pooled_calls(compute, mocker, tmp_path):  # noqa: F811
    from test_populate_batch import ROWS, SHOUT, _entry, _registry, _reviewer, _Store

    calls = []

    def slow_shout(text):
        calls.append(text)
        if text == "row 0":
            raise KeyboardInterrupt("SIGTERM")
        return text.upper()

    _registry(mocker, compute, [_entry("slow_shout", slow_shout)])
    store = _Store(ROWS, columns=("text", "out"))
    with pytest.raises(KeyboardInterrupt):
        _reviewer(compute, store, tmp_path).run_populate_batch(
            list(ROWS), {"compute": SHOUT}, concurrency=2
        )
    assert len(calls) < len(ROWS)
    assert all(vals.get("out") is None for vals in store.values.values())


def test_stop_now_records_mode(tmp_path):
    root = _make_study(tmp_path / "study")

    def _interrupt(event, info):
        if event == "batch_finished":
            request_run_stop(root, mode="now")
            raise KeyboardInterrupt("SIGTERM")

    with pytest.raises(KeyboardInterrupt):
        execute_run(plan_run(root), on_event=_interrupt, run_id="r-now")
    record = RunRecord.load(root, "r-now")
    assert record.data["state"] == "stopped"
    assert record.data["stop"]["mode"] == "now"
    assert read_active_run_lock(root) is None


@pytest.mark.parametrize("n_rows, stopped", [(3, True), (1, False)])
def test_should_stop_ends_batch_loop(n_rows, stopped):
    from test_cip002d_runner_edge_cases import FakeReviewer, _btn, _df

    rev = FakeReviewer(_df([None] * n_rows))
    out = runner.run_populate_all_rows(rev, "_b", _btn(batch=1), should_stop=lambda: True)
    assert out.stopped is stopped and out.has_more is stopped
    assert out.n_ok == 1
    assert rev.df["out"].tolist()[0] == "done"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cli_stop(tmp_path, capsys, monkeypatch):
    with pytest.raises(SystemExit) as exc:
        cli_main(["stop", "--root", str(tmp_path)])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        cli_main(["stop", "--root", str(tmp_path), "--now"])
    assert exc.value.code == 2
    assert "no matching run is active" in capsys.readouterr().err
    lock = acquire_run_lock(tmp_path, stages=["s1"], run_id="r-1")
    try:
        with pytest.raises(SystemExit) as exc:
            cli_main(["stop", "--root", str(tmp_path)])
        assert exc.value.code == 0
        assert "stop after its current batch" in capsys.readouterr().out

        sent = []
        monkeypatch.setattr(runner.os, "kill", lambda pid, sig: sent.append(sig))
        with pytest.raises(SystemExit) as exc:
            cli_main(["stop", "--root", str(tmp_path), "--now"])
        assert exc.value.code == 0
        assert [s for s in sent if s != 0] == [signal.SIGTERM]
        with pytest.raises(SystemExit) as exc:
            cli_main(["stop", "--root", str(tmp_path)])
        assert "already stopping now" in capsys.readouterr().out
    finally:
        lock.release()


def test_cli_run_stopped_exits_130(tmp_path, capsys, monkeypatch):
    root = _batched_study(tmp_path / "study")
    real = execute_run

    def _execute(plan, **kwargs):
        report = kwargs["on_event"]
        stop = _stop_on_first("batch_finished", plan.root)

        def _both(event, info):
            stop(event, info)
            report(event, info)

        kwargs["on_event"] = _both
        return real(plan, **kwargs)

    monkeypatch.setattr("referia.assess.pipeline_run.execute_run", _execute)
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(root), "--yes"])
    assert exc.value.code == 130
    captured = capsys.readouterr()
    assert "Run stopped after batch." in captured.err
    assert "stopped" in captured.out
    assert "stopped in 01_copy; rows done so far are saved" in captured.out


# ---------------------------------------------------------------------------
# Web
# ---------------------------------------------------------------------------

def _write_status(root, **status):
    path = root / ".referia-run" / "status.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(status))


def test_status_panel_offers_both_stops(tmp_path, spawned):  # noqa: F811
    root = _web_study(tmp_path)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        rid = _run_id(client.post("/run-pipeline/run/start").text)
        _write_status(root, run_id=rid, state="running", current_stage="01_copy")
        html = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "Stop after batch" in html and "Stop now" in html
        assert 'hx-post="/run-pipeline/run/stop"' in html and "hx-confirm" in html

        _write_status(root, run_id=rid, state="running", current_stage="01_copy",
                      stop_requested={"mode": "after_batch", "requested_at": "2026-01-01T00:00:00Z"})
        html = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "Stopping after this batch" in html and "Stop after batch" not in html
        assert "Stop now" in html

        _write_status(root, run_id=rid, state="running", current_stage="01_copy", pid=4242,
                      stop_requested={"mode": "now", "requested_at": "2026-01-01T00:00:00Z"})
        html = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "Stopping…" in html and "Stop now" not in html and "4242" in html

        _write_status(root, run_id=rid, state="stopped", error=STOPPED_AFTER_BATCH)
        html = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "run-stopped" in html and "every 2s" not in html and "Stop now" not in html


def test_stop_route(tmp_path, spawned):  # noqa: F811
    root = _web_study(tmp_path)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        rid = _run_id(client.post("/run-pipeline/run/start").text)
        proc = _TermProc()
        app.state.pipeline_processes[rid] = proc

        assert client.post("/run-pipeline/run/stop", data={"run_id": "other"}).status_code == 400
        bad = client.post("/run-pipeline/run/stop", data={"run_id": rid, "mode": "later"})
        assert bad.status_code == 400

        # The spawned process has not taken the lock yet: nothing to ask.
        assert client.post("/run-pipeline/run/stop", data={"run_id": rid}).status_code == 200

        lock = acquire_run_lock(root, stages=["01_copy"], run_id=rid)
        try:
            html = client.post("/run-pipeline/run/stop", data={"run_id": rid}).text
            assert "Stopping after this batch" in html
            assert read_stop_request(root, rid)["source"] == "run_button"

            html = client.post("/run-pipeline/run/stop", data={"run_id": rid, "mode": "now"}).text
            assert proc.terminated and "Stopping…" in html
            assert read_stop_request(root, rid)["mode"] == "now"
        finally:
            lock.release(state="stopped")


def test_root_mode_stop_route(tmp_path, spawned):  # noqa: F811
    study = _make_study(tmp_path / "study")
    hub = study / "hub"
    hub.mkdir()
    (hub / "items.json").write_text(json.dumps([{"id": "r1"}]))
    (hub / "_referia.yml").write_text(yaml.safe_dump({
        "referia_config_version": 1,
        "input": {"type": "json", "filename": "items.json", "index": "id"},
        "review": [{"type": "RunButton", "args": {"name": "all", "root": ".."}}],
    }))
    app = create_app(root=str(study))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        rid = _run_id(client.post("/hub/run-pipeline/all/start").text)
        lock = acquire_run_lock(study, stages=["01_copy"], run_id=rid)
        try:
            html = client.post("/hub/run-pipeline/all/stop", data={"run_id": rid}).text
            assert "Stopping after this batch" in html
        finally:
            lock.release(state="stopped")


def test_seconds_since_ignores_a_bad_stamp():
    assert run_routes._seconds_since("not a time") is None
