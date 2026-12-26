"""CIP-0034: stored populate-batch exceptions reach the log and the run record."""

from __future__ import annotations

import logging

from referia.assess.pipeline_run import RunPlan, StagePlan, execute_run
from referia.assess.run_record import RunRecord
from referia.assess.runner import PopulateBatchResult, run_populate_all_rows
from referia.assess.stage_checks import StageCheck

from test_cip002d_pipeline_run import _summary
from test_cip002d_runner_edge_cases import FakeReviewer, _btn, _df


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
