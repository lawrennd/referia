"""CIP-0034: stored populate-batch exceptions reach the log and the run record."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

from referia.assess.pipeline_run import RunPlan, StagePlan, execute_run, plan_run
from referia.assess.run_record import RunRecord
from referia.assess.runner import (
    PopulateBatchResult,
    run_populate_all_rows,
    unregistered_compute_functions,
)
from referia.assess.stage_checks import StageCheck
from referia.web import run_routes

from test_cip002d_pipeline_run import _cli, _make_study, _summary
from test_cip002d_runner_edge_cases import FakeReviewer, _btn, _df
from test_cip002f_serve_variants import clean_candidates  # noqa: F401  (fixture)


def test_batch_failure_log_includes_stored_exception(caplog):
    """The overnight log showed ``NoneType: None`` because ``log.exception``
    ran outside ``except``. The stored ``RuntimeError`` must appear instead.
    """
    rev = FakeReviewer(_df(["", ""]), fail_rows={"r0", "r1"})
    with caplog.at_level(logging.ERROR, logger="referia.assess.runner"):
        result = run_populate_all_rows(rev, "_b", _btn(concurrency=2, batch=2))

    assert result.n_ok == 0
    assert result.n_fail == 2
    text = caplog.text
    assert "NoneType: None" not in text
    assert "RuntimeError" in text
    assert "boom r0" in text
    assert "boom r1" in text


def test_serial_failure_log_still_includes_exception(caplog):
    rev = FakeReviewer(_df([""]), fail_rows={"r0"})
    with caplog.at_level(logging.ERROR, logger="referia.assess.runner"):
        result = run_populate_all_rows(rev, "_b", _btn(concurrency=1))

    assert result.n_fail == 1
    assert "RuntimeError" in caplog.text
    assert "boom r0" in caplog.text
    assert "NoneType: None" not in caplog.text


class _FailingReviewer:
    def __init__(self, field):
        self.field = field
        self.saved = 0

    def resolve_execute_specs(self):
        return [{"field": self.field}]

    def save_flows(self):
        self.saved += 1


def test_run_record_stores_grouped_failure_causes(tmp_path, monkeypatch):
    def _open(path):
        return _FailingReviewer("_a")

    def _run_all(reviewer, field, spec, *, force_refresh=False, on_batch=None, should_stop=None):
        out = PopulateBatchResult(
            field=field, label=field, target="t", n_total=2, n_ok=0, n_fail=2
        )
        out.failures = {
            "r1": RuntimeError("unable to open database file"),
            "r2": RuntimeError("unable to open database file"),
        }
        if on_batch is not None:
            on_batch(out)
        return out

    monkeypatch.setattr(
        "referia.assess.pipeline_run.run_populate_all_rows", _run_all
    )
    plan = RunPlan(
        root=tmp_path,
        stages=[
            StagePlan(
                id="s1",
                path=str(tmp_path / "s1.md"),
                run=True,
                execute=["_a"],
                buttons=[_summary("_a", n_to_run=2)],
            )
        ],
    )
    result = execute_run(plan, opener=_open, run_id="r-cache")
    assert result.state == "failed"

    record = RunRecord.load(tmp_path, "r-cache")
    button = record.data["stages"][0]["buttons"][0]
    assert button["errors"] == [
        {
            "error": "RuntimeError: unable to open database file",
            "count": 2,
            "first": "r1",
        }
    ]
    assert result.stages[0].failure_causes["_a"][0]["error"].startswith(
        "RuntimeError:"
    )


def test_total_row_failure_leads_ahead_of_consequential_check(tmp_path, monkeypatch):
    def _open(path):
        return _FailingReviewer("_a")

    def _run_all(reviewer, field, spec, *, force_refresh=False, on_batch=None, should_stop=None):
        out = PopulateBatchResult(
            field=field, label=field, target="t", n_total=2, n_ok=0, n_fail=2
        )
        out.failures = {
            "r1": RuntimeError("unable to open database file"),
            "r2": RuntimeError("unable to open database file"),
        }
        if on_batch is not None:
            on_batch(out)
        return out

    monkeypatch.setattr(
        "referia.assess.pipeline_run.run_populate_all_rows", _run_all
    )
    plan = RunPlan(
        root=tmp_path,
        stages=[
            StagePlan(
                id="s1",
                path=str(tmp_path / "s1.md"),
                run=True,
                execute=["_a"],
                buttons=[_summary("_a", n_to_run=2)],
                checks=[
                    StageCheck(
                        name="chunks without concern extraction",
                        store="extracts.parquet",
                        measure="missing",
                        max=0,
                        on_fail="stop",
                    )
                ],
            )
        ],
    )
    result = execute_run(plan, opener=_open, run_id="r-lead")
    assert result.state == "failed"
    assert "2 row(s) failed in s1" in result.error
    assert "unable to open database file" in result.error
    assert result.error.index("row(s) failed") < result.error.index("check")


def test_cli_summary_prints_failure_causes_without_verbose(tmp_path, capsys):
    from referia.cli import _print_run_result
    from referia.assess.pipeline_run import RunResult, StageResult

    stage = StageResult(id="s1", n_ok=0, n_fail=2)
    stage.failures = {"_a": ["r1", "r2"]}
    stage.failure_causes = {
        "_a": [
            {
                "error": "RuntimeError: unable to open database file",
                "count": 2,
                "first": "r1",
            }
        ]
    }
    result = RunResult(
        run_id="r-1",
        state="failed",
        error="2 row(s) failed in s1: RuntimeError: unable to open database file",
        stages=[stage],
    )
    _print_run_result(result)
    out = capsys.readouterr().out
    assert "2 failed: RuntimeError: unable to open database file (first: r1)" in out


# -- dry-run warning for functions the compute profile lacks -------------------------


def _candidate_study(root, function="stage_fn", effect="pure"):
    """Two-stage study whose first button calls a candidate in ``_compute/``."""
    _make_study(root, second_function=function)
    stage = root / "01_copy.md"
    stage.write_text(
        stage.read_text(encoding="utf-8").replace("render_liquid", function), encoding="utf-8"
    )
    folder = root / "_compute"
    folder.mkdir()
    (folder / "fns.py").write_text(
        "from vongole import Spec\n"
        "from vongole.candidates import candidate\n\n"
        f'@candidate("{function}", Spec(inputs={{"x": "str"}}, outputs="str", effect="{effect}"))\n'
        f"def {function}(x='', template=''):\n"
        "    return x\n",
        encoding="utf-8",
    )
    return root


def test_dry_run_warns_about_unregistered_function(tmp_path, capsys):
    root = _candidate_study(tmp_path / "study")
    # 02_more cannot open yet, so its button is judged from the raw config.
    expected = {"01_copy": {"_copy": ["stage_fn"]}, "02_more": {"_more": ["stage_fn"]}}
    assert plan_run(root).unregistered_functions == expected

    code, out, _ = _cli(["--root", str(root), "--dry-run"], capsys)
    assert code == 0
    assert "WARNING: _copy calls stage_fn, not registered" in out
    assert "--candidate-path" in out
    code, out, _ = _cli(["--root", str(root), "--dry-run", "--format", "json"], capsys)
    assert json.loads(out)["unregistered_functions"] == expected
    assert "01_copy/_copy calls stage_fn" in run_routes._plan_html(plan_run(root), "run")


def test_no_warning_when_function_is_registered(tmp_path, clean_candidates):  # noqa: F811
    plain = plan_run(_make_study(tmp_path / "plain"))
    assert plain.unregistered_functions == {}
    root = _candidate_study(tmp_path / "study")
    assert plan_run(root, compute_profile="development").unregistered_functions == {}


def test_declared_external_effect_needs_confirmation(tmp_path, clean_candidates):  # noqa: F811
    root = _candidate_study(tmp_path / "study", effect="external")
    plan = plan_run(root, compute_profile="development")
    assert plan.stages[0].buttons[0].has_external_effect
    assert plan.n_external_rows == 2 and plan.needs_confirmation


def test_unregistered_covers_function_args_and_skips_templates():
    compute = SimpleNamespace(_compute_functions_list=lambda: [{"name": "known"}])
    reviewer = SimpleNamespace(_data=SimpleNamespace(_compute=compute))
    spec = [
        {"function": "known", "function_args": {"f": "helper", "g": "known"}},
        {"function": "{{ fn }}"},
        {"function": "gone"},
        {"function": "gone"},
    ]
    assert unregistered_compute_functions(reviewer, spec) == ["helper", "gone"]
    assert unregistered_compute_functions(None, spec) == []


def test_unreadable_registry_reports_nothing():
    def broken():
        raise RuntimeError("no registry")

    compute = SimpleNamespace(_compute_functions_list=broken)
    reviewer = SimpleNamespace(_data=SimpleNamespace(_compute=compute))
    assert unregistered_compute_functions(reviewer, {"function": "gone"}) == []
