"""Tests for CIP-002D Tasks 5 & 6: ``referia run`` and the ``RunButton``.

- Engine: ``referia.assess.pipeline_run`` (stage selection, dry run, run loop)
- CLI: ``referia run`` (dry run, confirmation, exit codes)
- Web: ``referia.web.run_routes`` (plan, start, status)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess import pipeline_run as pr
from referia.assess.pipeline_run import (
    PipelineRunError,
    RunPlan,
    StagePlan,
    execute_run,
    missing_stage_outputs,
    plan_run,
    select_run_stages,
)
from referia.assess.runner import (
    PopulateBatchResult,
    PopulatePlanSummary,
    RunAlreadyActiveError,
    acquire_run_lock,
    read_active_run_lock,
    read_run_status,
)
from referia.cli import main as cli_main
from referia.web import run_routes
from referia.web.app import create_app
from referia.web.page_token import TOKEN_HEADER


# ---------------------------------------------------------------------------
# Study fixtures
# ---------------------------------------------------------------------------

def _button(field: str, target: str, template: str, row_arg: str, function="render_liquid"):
    return {
        "type": "PopulateButton",
        "field": field,
        "args": {
            "target": target,
            "description": field,
            "compute": {
                "field": target,
                "function": function,
                "args": {"template": template},
                "row_args": {"x": row_arg},
                "refresh": True,
            },
        },
    }


def _write_stage(root: Path, name: str, meta: dict) -> Path:
    path = root / f"{name}.md"
    body = {"layout": "referia", "referia_config_version": 1, **meta}
    path.write_text("---\n" + yaml.safe_dump(body, sort_keys=False) + "---\n", encoding="utf-8")
    return path


def _make_study(root: Path, *, run_button: dict | None = None, second_function="render_liquid"):
    """Two stages: ``01_copy`` (items.json -> a.csv) then ``02_more`` (a.csv -> b.csv)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "items.json").write_text(
        json.dumps([{"id": "r1", "src": "a"}, {"id": "r2", "src": "b"}]), encoding="utf-8"
    )
    review = [{"type": "Textarea", "field": "copied"}, _button("_copy", "copied", "{{ x }}-c", "src")]
    if run_button is not None:
        review.append(run_button)
    _write_stage(root, "01_copy", {
        "input": {"type": "json", "filename": "items.json", "index": "id"},
        "output": {"type": "csv", "filename": "a.csv", "index": "id", "columns": ["copied"]},
        "review": review,
        "execute": ["_copy"],
    })
    _write_stage(root, "02_more", {
        "input": {"type": "csv", "filename": "a.csv", "index": "id"},
        "output": {"type": "csv", "filename": "b.csv", "index": "id", "columns": ["more"]},
        "review": [
            {"type": "Textarea", "field": "more"},
            _button("_more", "more", "{{ x }}-m", "copied", function=second_function),
        ],
        "execute": ["_more"],
    })
    return root


def _summary(field="_x", n_to_run=2, n_total=2, external=False):
    return PopulatePlanSummary(
        field=field, label=field, target="t", n_total=n_total, n_to_run=n_to_run,
        n_ticked_refresh=0, n_skipped_filled=0, n_empty_inputs=0,
        has_external_effect=external, effects=("external",) if external else (),
    )


# ---------------------------------------------------------------------------
# Stage selection
# ---------------------------------------------------------------------------

_ORDER = ["a", "b", "c"]
_EDGES = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]
_EXEC = {"b": ["x"], "c": ["y"]}


def test_select_defaults_start_at_first_execute_stage():
    scope, run = select_run_stages(_ORDER, _EDGES, _EXEC)
    assert scope == ["a", "b", "c"]
    assert run == {"b", "c"}


def test_select_to_from_and_only():
    assert select_run_stages(_ORDER, _EDGES, _EXEC, to="b") == (["a", "b"], {"b"})
    assert select_run_stages(_ORDER, _EDGES, _EXEC, from_stage="c") == (_ORDER, {"c"})
    assert select_run_stages(_ORDER, _EDGES, _EXEC, only="b") == (["a", "b"], {"b"})


def test_select_without_execute_runs_nothing():
    assert select_run_stages(_ORDER, _EDGES, {}) == (_ORDER, set())


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"only": "b", "to": "c"}, "--only cannot be combined"),
        ({"to": "nope"}, "is not a stage"),
        ({"from_stage": "nope"}, "is not a stage"),
        ({"to": "b", "from_stage": "c"}, "is not an ancestor"),
    ],
)
def test_select_rejects_bad_ranges(kwargs, message):
    with pytest.raises(PipelineRunError, match=message):
        select_run_stages(_ORDER, _EDGES, _EXEC, **kwargs)


def test_missing_stage_outputs(tmp_path):
    (tmp_path / "there.csv").write_text("id\n")
    meta = {"output": {"type": "csv", "filename": "there.csv"}, "pack": {"type": "csv", "filename": "gone.csv"}}
    path = tmp_path / "s.md"
    assert missing_stage_outputs(path, meta) == ["gone.csv"]


def test_plan_run_errors_for_bad_root(tmp_path):
    with pytest.raises(PipelineRunError, match="not a directory"):
        plan_run(tmp_path / "absent")
    with pytest.raises(PipelineRunError, match="no layout: referia stages"):
        plan_run(tmp_path)


# ---------------------------------------------------------------------------
# End-to-end engine run on a real study
# ---------------------------------------------------------------------------

def test_plan_and_run_two_stages(tmp_path):
    root = _make_study(tmp_path / "study")
    plan = plan_run(root)
    assert [s.id for s in plan.run_stages] == ["01_copy", "02_more"]
    first, second = plan.stages
    assert [(b.field, b.n_to_run, b.n_total) for b in first.buttons] == [("_copy", 2, 2)]
    # 02_more cannot open until 01_copy has written a.csv.
    assert second.error and second.buttons == []
    assert second.uncounted_external is False
    assert plan.needs_confirmation is False

    events = []
    result = execute_run(plan, on_event=lambda e, info: events.append(e))
    assert result.ok and result.state == "completed"
    assert [(s.id, s.n_ok, s.saved) for s in result.stages] == [("01_copy", 2, True), ("02_more", 2, True)]
    assert "a-c-m" in (root / "b.csv").read_text()
    assert events[-1] == "run_finished"
    status = read_run_status(root)
    assert status["state"] == "completed" and "progress" not in status
    assert read_active_run_lock(root) is None


def test_from_with_missing_ancestor_stops_before_lock(tmp_path):
    root = _make_study(tmp_path / "study")
    plan = plan_run(root, from_stage="02_more", count_rows=False)
    assert plan.missing_ancestors == {"01_copy": ["a.csv"]}
    with pytest.raises(PipelineRunError, match="no saved output"):
        execute_run(plan, opener=lambda _p: pytest.fail("must not open a stage"))
    assert read_active_run_lock(root) is None


def test_uncounted_stage_with_external_function_needs_confirmation(tmp_path):
    root = _make_study(tmp_path / "study", second_function="llm_summarise")
    plan = plan_run(root)
    assert plan.uncounted_external_stages == ["02_more"]
    assert plan.needs_confirmation


def test_raw_execute_button_not_in_config_counts_as_external():
    meta = {"review": [_button("_copy", "c", "t", "x")]}
    assert pr._raw_execute_may_be_external(meta, ["_copy"], None) is False
    assert pr._raw_execute_may_be_external(meta, ["_expanded"], None) is True


# ---------------------------------------------------------------------------
# Run loop with fake reviewers
# ---------------------------------------------------------------------------

class _FakeReviewer:
    def __init__(self, field):
        self.field = field
        self.saved = 0

    def resolve_execute_specs(self):
        return [{"field": self.field}]

    def save_flows(self):
        self.saved += 1


def _fake_plan(root: Path) -> RunPlan:
    return RunPlan(
        root=root,
        stages=[
            StagePlan(id="s1", path=str(root / "s1.md"), run=True, execute=["_a"],
                      buttons=[_summary("_a", n_to_run=2)]),
            StagePlan(id="s2", path=str(root / "s2.md"), run=True, execute=["_b"]),
        ],
    )


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    """Patch the batch loop: ``s1`` fails one row; progress is captured."""
    reviewers = {}
    seen_progress = []

    def _open(path):
        name = Path(path).stem
        reviewers[name] = _FakeReviewer("_a" if name == "s1" else "_b")
        return reviewers[name]

    def _run_all(reviewer, field, spec, *, force_refresh=False, on_batch=None, should_stop=None):
        fail = 1 if field == "_a" else 0
        out = PopulateBatchResult(field=field, label=field, target="t", n_total=2,
                                  n_ok=2 - fail, n_fail=fail)
        if fail:
            out.failures = {"r2": RuntimeError("boom")}
        on_batch(out)
        seen_progress.append(read_run_status(tmp_path)["progress"])
        return out

    monkeypatch.setattr(pr, "run_populate_all_rows", _run_all)
    return SimpleNamespace(root=tmp_path, open=_open, reviewers=reviewers, progress=seen_progress)


def test_failing_row_stops_after_saving_stage(fake_run):
    result = execute_run(_fake_plan(fake_run.root), opener=fake_run.open, run_id="r-1")
    assert result.run_id == "r-1"
    assert result.state == "failed" and "1 row(s) failed in s1" in result.error
    assert [s.id for s in result.stages] == ["s1"]
    assert fake_run.reviewers["s1"].saved == 1
    assert result.stages[0].failures == {"_a": ["r2"]}
    assert fake_run.progress[0] == {"stage": "s1", "n_ok": 1, "n_fail": 1, "button": "_a", "n_total": 2}
    assert read_run_status(fake_run.root)["state"] == "failed"


def test_batch_finished_event_carries_counts_and_causes(fake_run):
    events = []
    execute_run(_fake_plan(fake_run.root), opener=fake_run.open,
                on_event=lambda e, info: events.append((e, info)))
    batches = [info for e, info in events if e == "batch_finished"]
    assert batches[0] == {
        "stage": "s1", "field": "_a", "n_ok": 1, "n_fail": 1, "n_total": 2,
        "errors": [{"error": "RuntimeError: boom", "count": 1, "first": "r2"}],
    }


def test_failure_causes_groups_ranks_and_truncates():
    failures = {
        "r1": ValueError("not registered"),
        "r2": ValueError("not registered"),
        "r3": KeyError("x"),
        "r4": RuntimeError("line one\nline two " + "y" * 300),
    }
    causes = pr.failure_causes(failures, width=40)
    assert causes[0] == {"error": "ValueError: not registered", "count": 2, "first": "r1"}
    assert {c["error"] for c in causes[1:]} == {"KeyError: 'x'", "RuntimeError: line one"}
    assert pr.failure_causes(failures, limit=1) == causes[:1]
    assert pr.failure_causes({}) == []


def test_allow_partial_continues(fake_run):
    result = execute_run(_fake_plan(fake_run.root), opener=fake_run.open, allow_partial=True)
    assert result.state == "partial" and not result.ok
    assert result.n_fail == 1
    assert [s.id for s in result.stages] == ["s1", "s2"]
    assert "n_total" not in fake_run.progress[1]


def test_missing_compute_spec_fails_run(tmp_path, monkeypatch):
    monkeypatch.setattr(
        pr, "run_populate_all_rows",
        lambda *a, **k: PopulateBatchResult(field="_a", label="", target="", n_total=0,
                                            missing_compute_spec=True),
    )
    with pytest.raises(PipelineRunError, match="has no compute"):
        execute_run(_fake_plan(tmp_path), opener=lambda p: _FakeReviewer("_a"))
    status = read_run_status(tmp_path)
    assert status["state"] == "failed" and "has no compute" in status["error"]
    assert read_active_run_lock(tmp_path) is None


def test_second_run_refused_while_locked(tmp_path):
    lock = acquire_run_lock(tmp_path, stages=["s1"])
    try:
        with pytest.raises(RunAlreadyActiveError):
            execute_run(_fake_plan(tmp_path), opener=lambda p: _FakeReviewer("_a"))
    finally:
        lock.release()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli(args, capsys):
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", *args])
    out = capsys.readouterr()
    return exc.value.code, out.out, out.err


def _crafted_plan(root: Path) -> RunPlan:
    return RunPlan(
        root=root,
        counted=True,
        stages=[
            StagePlan(id="s0", path="s0.md", run=False),
            StagePlan(id="s1", path="s1.md", run=True, execute=["_a"],
                      buttons=[_summary("_a", n_to_run=3, external=True)]),
            StagePlan(id="s2", path="s2.md", run=True, execute=["_b"],
                      error="FileNotFoundError: a.csv", uncounted_external=True),
            StagePlan(id="s3", path="s3.md", run=True),
        ],
    )


def test_cli_dry_run_text_and_json(tmp_path, capsys):
    root = _make_study(tmp_path / "study")
    code, out, _ = _cli(["--root", str(root), "--dry-run"], capsys)
    assert code == 0
    assert "_copy" in out and "2 of 2" in out

    code, out, _ = _cli(["--root", str(root), "--dry-run", "--from", "02_more", "--format", "json"], capsys)
    assert code == 1
    data = json.loads(out)
    assert data["missing_ancestors"] == {"01_copy": ["a.csv"]}


def test_cli_formats_external_and_uncounted(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: _crafted_plan(tmp_path))
    code, out, _ = _cli(["--dry-run"], capsys)
    assert code == 0
    assert "s0" in out and "saved" in out
    assert "3 of 2 row(s) to run" in out and "[external]" in out
    assert "rows not counted (inputs not ready)" in out
    assert "may call an external service" in out
    assert "Rows calling an external service: 3" in out
    assert "Plus uncounted rows in: s2" in out
    assert "s3  open and save (no execute list)" in out

    code, out, _ = _cli(["--dry-run", "--format", "json"], capsys)
    assert json.loads(out)["uncounted_external_stages"] == ["s2"]


def test_cli_requires_confirmation(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: _crafted_plan(tmp_path))
    monkeypatch.setattr(pr, "execute_run", lambda *a, **k: pytest.fail("must not run"))

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    code, _, err = _cli([], capsys)
    assert code == 2 and "pass --yes" in err and "uncounted rows in s2" in err

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    code, out, _ = _cli([], capsys)
    assert code == 1 and "Cancelled." in out


def test_cli_missing_ancestor_exits_2(tmp_path, capsys):
    root = _make_study(tmp_path / "study")
    code, out, _ = _cli(["--root", str(root), "--from", "02_more"], capsys)
    assert code == 2
    assert "Cannot run" in out


def test_cli_argument_errors(tmp_path, capsys):
    code, _, err = _cli(["--candidate-path", "x"], capsys)
    assert code == 1 and "--candidate-path requires" in err
    code, _, err = _cli(["--root", str(tmp_path)], capsys)
    assert code == 2 and "no layout: referia stages" in err


def test_cli_run_reports_result(tmp_path, capsys, monkeypatch):
    plan = RunPlan(root=tmp_path, stages=[StagePlan(id="s1", path="s1.md", run=True, execute=["_a"])])
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: plan)
    seen = {}

    def _execute(p, **kwargs):
        seen.update(kwargs)
        for event, info in [
            ("stage_started", {"stage": "s1"}),
            ("button_finished", {"stage": "s1", "field": "_a", "n_ok": 1, "n_fail": 1}),
            ("stage_saved", {"stage": "s1"}),
        ]:
            kwargs["on_event"](event, info)
        return pr.RunResult(
            run_id="r-9", state="failed", error="1 row(s) failed in s1",
            stages=[pr.StageResult(id="s1", n_ok=1, n_fail=1, executed=["_a"],
                                   failures={"_a": ["r2"]}, saved=True)],
        )

    monkeypatch.setattr(pr, "execute_run", _execute)
    code, out, _ = _cli(["--yes", "--entry-point", "web", "--run-id", "r-9"], capsys)
    assert code == 1
    assert "> s1" in out and "_a: 1 ok, 1 failed" in out and "saved s1" in out
    assert "failed in s1/_a: r2" in out
    assert "Run r-9: failed (1 row(s) failed in s1)" in out
    assert seen["entry_point"] == "web" and seen["run_id"] == "r-9"

    code, out, _ = _cli(["--format", "json"], capsys)
    data = json.loads(out)
    assert data["run_id"] == "r-9" and data["stages"][0]["failures"] == {"_a": ["r2"]}


def test_cli_run_verbose_prints_batch_progress(tmp_path, capsys, monkeypatch):
    plan = RunPlan(root=tmp_path, stages=[StagePlan(id="s1", path="s1.md", run=True, execute=["_a"])])
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: plan)
    batch = {"stage": "s1", "field": "_a", "n_ok": 40, "n_fail": 10, "n_total": 200,
             "errors": [{"error": "ValueError: not registered", "count": 10, "first": "r7"}]}

    def _execute(p, **kwargs):
        for event, info in [
            ("stage_started", {"stage": "s1"}),
            ("button_started", {"stage": "s1", "field": "_a"}),
            ("batch_finished", batch),
            ("button_finished", {"stage": "s1", "field": "_a", "n_ok": 40, "n_fail": 10}),
        ]:
            kwargs["on_event"](event, info)
        return pr.RunResult(run_id="r-1", state="completed", stages=[])

    monkeypatch.setattr(pr, "execute_run", _execute)
    code, out, _ = _cli(["--yes"], capsys)
    assert code == 0 and "50/200" not in out and "not registered" not in out

    code, out, _ = _cli(["--yes", "-v"], capsys)
    assert code == 0
    assert "_a: 50/200, 10 failed" in out
    assert "10 failed: ValueError: not registered (first: r7)" in out


def test_format_batch_progress_rate_and_time_left():
    from referia.cli import _format_batch_progress

    info = {"field": "_a", "n_ok": 100, "n_fail": 0, "n_total": 400}
    assert _format_batch_progress(info, 60.0) == "_a: 100/400, 0 failed, 100 rows/min, ~3m00s left"
    assert _format_batch_progress({**info, "n_total": 100}, 60.0) == "_a: 100/100, 0 failed, 100 rows/min"
    assert _format_batch_progress({**info, "n_total": None}, 0.0) == "_a: 100, 0 failed"
    assert _format_batch_progress({**info, "n_total": 100_000}, 60.0).endswith("~16h39m left")


def test_cli_run_lock_error_exits_2(tmp_path, capsys, monkeypatch):
    plan = RunPlan(root=tmp_path, stages=[])
    monkeypatch.setattr(pr, "plan_run", lambda *a, **k: plan)

    def _busy(*a, **k):
        raise RunAlreadyActiveError({"run_id": "r-1", "pid": 1}, tmp_path)

    monkeypatch.setattr(pr, "execute_run", _busy)
    code, _, err = _cli([], capsys)
    assert code == 2 and "'r-1'" in err and "already active" in err


def test_cli_end_to_end(tmp_path, capsys):
    root = _make_study(tmp_path / "study")
    code, out, _ = _cli(["--root", str(root), "--format", "json"], capsys)
    assert code == 0
    assert json.loads(out)["state"] == "completed"
    assert (root / "b.csv").exists()


# ---------------------------------------------------------------------------
# RunButton routes
# ---------------------------------------------------------------------------

class _FakeProc:
    def __init__(self, returncode=None):
        self.returncode = returncode

    def poll(self):
        return self.returncode


def _web_study(tmp_path, **args):
    button = {"type": "RunButton", "args": {"description": "Run all", **args}}
    return _make_study(tmp_path / "study", run_button=button)


@pytest.fixture
def spawned(monkeypatch):
    calls = []

    def _spawn(cmd, log_path):
        calls.append((cmd, log_path))
        return _FakeProc()

    monkeypatch.setattr(run_routes, "spawn_run_process", _spawn)
    return calls


def _run_id(html: str) -> str:
    import re

    return re.search(r'"run_id": "([^"]+)"', html).group(1)


def test_run_button_plan_start_and_status(tmp_path, spawned):
    root = _web_study(tmp_path, refresh=True, allow_partial=True, to="02_more")
    app = create_app(user_file="01_copy.md", directory=str(root), compute_profile="development",
                     candidate_paths=[str(root)])
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        page = client.get("/").text
        assert 'hx-post="/run-pipeline/run/plan"' in page

        plan = client.post("/run-pipeline/run/plan").text
        assert "01_copy: _copy: 2 of 2 row(s) to run" in plan
        assert "rows not counted" in plan
        assert "Run 2 stage(s)" in plan

        started = client.post("/run-pipeline/run/start").text
        assert "Starting run" in started and 'hx-trigger="every 2s"' in started
        cmd, log_path = spawned[0]
        assert cmd[:4] == [sys.executable, "-m", "referia.cli", "run"]
        for flag in ("--yes", "--refresh", "--allow-partial", "--to", "--compute-profile", "--candidate-path"):
            assert flag in cmd
        assert cmd[cmd.index("--entry-point") + 1] == "web"
        rid = _run_id(started)
        assert cmd[cmd.index("--run-id") + 1] == rid
        assert log_path == root / ".referia-run" / f"{rid}.log"

        status_path = root / ".referia-run" / "status.json"
        status_path.parent.mkdir(exist_ok=True)
        status_path.write_text(json.dumps({
            "run_id": rid, "state": "running", "current_stage": "02_more",
            "progress": {"stage": "02_more", "n_ok": 1, "n_fail": 1, "n_total": 2},
            "finished_stages": ["01_copy"], "stage_counts": {"01_copy": {"n_ok": 2, "n_fail": 0}},
        }))
        running = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "Running 02_more: 2 of 2 row(s), 1 failed" in running
        assert "01_copy: 2 ok, 0 failed" in running
        assert "every 2s" in running

        status_path.write_text(json.dumps({
            "run_id": rid, "state": "failed", "error": "1 row(s) failed in 02_more",
            "finished_stages": ["01_copy", "02_more"], "stage_counts": {},
        }))
        done = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "every 2s" not in done and "Reload page" in done
        assert "02_more: saved" in done and "1 row(s) failed in 02_more" in done

        assert client.post("/run-pipeline/run/status").status_code == 400
        assert client.post("/run-pipeline/nope/plan").status_code == 404


def test_run_button_status_before_and_after_process_exit(tmp_path, spawned):
    root = _web_study(tmp_path)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        rid = _run_id(client.post("/run-pipeline/run/start").text)
        log = root / ".referia-run" / f"{rid}.log"
        log.parent.mkdir(exist_ok=True)
        log.write_text("error: something broke\n")
        app.state.pipeline_processes[rid].returncode = 2
        dead = client.post("/run-pipeline/run/status", data={"run_id": rid}).text
        assert "did not start" in dead and "something broke" in dead

        unknown = client.post("/run-pipeline/run/status", data={"run_id": "other"}).text
        assert "did not start" in unknown and "run-log" not in unknown and "other" not in unknown

        (root / "secret.log").write_text("top secret\n")
        traversal = client.post(
            "/run-pipeline/run/status", data={"run_id": "../secret"}
        ).text
        assert "top secret" not in traversal and "<script" not in traversal

        xss = client.post(
            "/run-pipeline/run/status", data={"run_id": "<script>alert(1)</script>"}
        ).text
        assert "<script" not in xss


def test_run_button_refuses_when_locked_or_missing_ancestor(tmp_path, spawned):
    root = _web_study(tmp_path, **{"from": "02_more"})
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        plan = client.post("/run-pipeline/run/plan").text
        assert "Cannot run" in plan and "run-confirm" not in plan
        assert "Cannot run" in client.post("/run-pipeline/run/start").text

        lock = acquire_run_lock(root, stages=["01_copy"], run_id="busy-run")
        try:
            busy = client.post("/run-pipeline/run/start").text
        finally:
            lock.release()
        assert "busy-run" in busy and "already in progress" in busy
    assert spawned == []


def test_run_button_bad_settings(tmp_path, spawned, monkeypatch):
    root = _web_study(tmp_path, to="nope")
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        for action in ("plan", "start"):
            resp = client.post(f"/run-pipeline/run/{action}").text
            assert "Could not plan the run" in resp and "nope" not in resp

        def _boom(*a, **k):
            raise RuntimeError("secret detail")

        monkeypatch.setattr(run_routes, "plan_run", _boom)
        resp = client.post("/run-pipeline/run/plan").text
        assert "See server log" in resp and "secret detail" not in resp


def test_run_button_spawn_failure(tmp_path, monkeypatch):
    root = _web_study(tmp_path)

    def _spawn(cmd, log_path):
        raise OSError("no exec")

    monkeypatch.setattr(run_routes, "spawn_run_process", _spawn)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        assert "See server log" in client.post("/run-pipeline/run/start").text


def test_run_button_root_outside_served_directory(tmp_path, spawned):
    root = _web_study(tmp_path, root="..")
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        assert client.post("/run-pipeline/run/plan").status_code == 403


def test_run_button_root_mode_prefixed_routes(tmp_path, spawned):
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
        plan = client.post("/hub/run-pipeline/all/plan").text
        assert "01_copy: _copy: 2 of 2" in plan
        rid = _run_id(client.post("/hub/run-pipeline/all/start").text)
        assert spawned[0][0][spawned[0][0].index("--root") + 1] == str(study.resolve())
        assert "Starting run" in client.post("/hub/run-pipeline/all/status", data={"run_id": rid}).text


def test_spawn_run_process_writes_log(tmp_path):
    log = tmp_path / "rt" / "x.log"
    proc = run_routes.spawn_run_process([sys.executable, "-c", "print('hello run')"], log)
    assert proc.wait(timeout=30) == 0
    assert "hello run" in log.read_text()


def test_run_button_render_uses_name():
    from referia.web.render import render_widget

    html = render_widget({"type": "RunButton", "args": {"name": "a b", "description": "<Go>"}}, None)
    assert 'hx-post="/run-pipeline/a%20b/plan"' in html
    assert "&lt;Go&gt;" in html


def test_plan_html_covers_every_stage_kind():
    plan = RunPlan(
        root=Path("."),
        counted=True,
        stages=[
            StagePlan(id="s0", path="s0.md", run=False),
            StagePlan(id="s1", path="s1.md", run=True, execute=["_a"],
                      buttons=[_summary("_a", n_to_run=3, external=True)]),
            StagePlan(id="s2", path="s2.md", run=True, execute=["_b"],
                      error="FileNotFoundError: a.csv", uncounted_external=True),
            StagePlan(id="s3", path="s3.md", run=True),
        ],
    )
    html = run_routes._plan_html(plan, "run")
    assert "s0: saved" in html
    assert "_a: 3 of 2 row(s) to run [external]" in html
    assert "may call an external service [external]" in html
    assert "s3: save only" in html
    assert "3 row(s) will call an external service." in html
    assert "Uncounted rows may also call an external service in: s2." in html
    assert "Run 3 stage(s)" in html


def test_run_command_passes_from_and_only(tmp_path):
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    settings = {"to": None, "from_stage": "s1", "only": None,
                "refresh": False, "allow_partial": False}
    cmd = run_routes._run_command(request, tmp_path, settings, "rid")
    assert cmd[cmd.index("--from") + 1] == "s1" and "--only" not in cmd
    settings.update(from_stage=None, only="s2")
    cmd = run_routes._run_command(request, tmp_path, settings, "rid")
    assert cmd[cmd.index("--only") + 1] == "s2" and "--from" not in cmd
    assert "--compute-profile" not in cmd and "--candidate-path" not in cmd


def test_log_tail_missing_log_is_empty(tmp_path):
    assert run_routes._log_tail(tmp_path, "no-such-run") == ""


def test_study_root_needs_config_on_disk():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as info:
        run_routes._study_root(None, SimpleNamespace(), {"args": {}})
    assert info.value.status_code == 404


def test_execute_list_ignores_non_list():
    assert pr._execute_list({"execute": "_a"}) == []
