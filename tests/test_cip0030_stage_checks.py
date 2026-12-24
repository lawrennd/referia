"""Tests for CIP-0030 Part 3: ``checks`` between stages and ``--accept``."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import PipelineRunError, execute_run, plan_run
from referia.assess.run_record import RunRecord
from referia.assess.stage_checks import (
    CheckSpecError,
    StageCheck,
    evaluate_check,
    latest_accepted_value,
    latest_stage_checks,
    measure_value,
    parse_accept,
    parse_checks,
    read_check_store,
)
from referia.check import _check_one
from referia.cli import main as cli_main
from referia.config.interface import Interface
from referia.web import run_routes
from referia.web.app import create_app
from referia.web.check_panel import render_stage_checks_panel


# ---------------------------------------------------------------------------
# Study fixtures
# ---------------------------------------------------------------------------

def _button(field, target, template, row_arg):
    return {
        "type": "PopulateButton",
        "field": field,
        "args": {
            "target": target,
            "description": field,
            "compute": {
                "field": target,
                "function": "render_liquid",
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


def _write_items(root: Path, n: int) -> None:
    rows = [{"id": f"r{i}", "src": chr(ord("a") + i)} for i in range(n)]
    (root / "items.json").write_text(json.dumps(rows), encoding="utf-8")


def _make_study(root: Path, checks: list[dict], *, n_items: int = 2, run_button=False) -> Path:
    """``01_copy`` (items.json -> a.csv, with *checks*) then ``02_more`` (a.csv -> b.csv)."""
    root.mkdir(parents=True, exist_ok=True)
    _write_items(root, n_items)
    review = [{"type": "Textarea", "field": "copied"}, _button("_copy", "copied", "{{ x }}-c", "src")]
    if run_button:
        review.append({"type": "RunButton", "args": {"description": "Run all"}})
    _write_stage(root, "01_copy", {
        "input": {"type": "json", "filename": "items.json", "index": "id"},
        "output": {"type": "csv", "filename": "a.csv", "index": "id", "columns": ["copied"]},
        "review": review,
        "execute": ["_copy"],
        "checks": checks,
    })
    _write_stage(root, "02_more", {
        "input": {"type": "csv", "filename": "a.csv", "index": "id"},
        "output": {"type": "csv", "filename": "b.csv", "index": "id", "columns": ["more"]},
        "review": [
            {"type": "Textarea", "field": "more"},
            _button("_more", "more", "{{ x }}-m", "copied"),
        ],
        "execute": ["_more"],
    })
    return root


def _run(root: Path, **kwargs):
    return execute_run(plan_run(root), **kwargs)


ROWS = {"name": "row_count", "store": "a.csv", "measure": "rows"}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def test_parse_checks_accepts_a_full_spec():
    [check] = parse_checks([{
        **ROWS, "expect": 2, "tolerance": 0.1, "max_change": 0.5, "on_fail": "stop",
        "where": {"copied": ["a-c", "b-c"]},
    }])
    assert check == StageCheck(
        name="row_count", store="a.csv", measure="rows", where={"copied": ["a-c", "b-c"]},
        expect=2, tolerance=0.1, max_change=0.5, on_fail="stop",
    )
    assert parse_checks(None) == []


@pytest.mark.parametrize(
    "raw, message",
    [
        ({"name": "x"}, "must be a list"),
        (["x"], "must be a mapping"),
        ([{"store": "a.csv", "measure": "rows", "min": 1}], "name"),
        ([{**ROWS, "min": 1}, {**ROWS, "min": 2}], "two checks are named"),
        ([{**ROWS, "min": 1, "colour": "red"}], "colour"),
        ([{"name": "x", "measure": "rows", "min": 1}], "store"),
        ([{**ROWS, "measure": "median", "min": 1}], "rows, missing"),
        ([{**ROWS, "measure": "max", "min": 1}], "column"),
        ([{**ROWS, "column": "copied", "min": 1}], "column"),
        ([{**ROWS, "where": ["a"], "min": 1}], "where"),
        ([ROWS], "at least one of expect"),
        ([{**ROWS, "min": 1, "tolerance": 0.1}], "tolerance"),
        ([{**ROWS, "expect": 1, "tolerance": -1}], "tolerance"),
        ([{**ROWS, "max_change": -1}], "max_change"),
        ([{**ROWS, "min": 1, "on_fail": "panic"}], "on_fail"),
        ([{**ROWS, "min": "1"}], "must be a number"),
        ([{**ROWS, "min": True}], "must be a number"),
    ],
)
def test_parse_checks_rejects_bad_specs(raw, message):
    with pytest.raises(CheckSpecError, match=message):
        parse_checks(raw)


def test_parse_accept():
    assert parse_accept(None) == {}
    assert parse_accept(["row_count: two dropped on purpose"]) == {
        "row_count": "two dropped on purpose"
    }
    for bad in ("row_count", "row_count:", ": reason"):
        with pytest.raises(ValueError):
            parse_accept([bad])


# ---------------------------------------------------------------------------
# Measuring and evaluating
# ---------------------------------------------------------------------------

@pytest.fixture
def scores(tmp_path):
    pd.DataFrame({
        "id": ["a", "b", "c", "d"],
        "group": ["x", "x", "y", "y"],
        "score": [1.0, None, 3.0, 4.0],
    }).to_csv(tmp_path / "scores.csv", index=False)
    return tmp_path


def _check(**kw):
    return StageCheck(**{"name": "c", "store": "scores.csv", "measure": "rows", **kw})


def test_measures(scores):
    df = read_check_store(scores / "scores.csv")
    assert measure_value(df, _check()) == 4
    assert measure_value(df, _check(where={"group": "x"})) == 2
    assert measure_value(df, _check(where={"group": ["x", "y"]})) == 4
    assert measure_value(df, _check(measure="missing", column="score")) == 1
    assert measure_value(df, _check(measure="distinct", column="group")) == 2
    assert measure_value(df, _check(measure="min", column="score")) == 1.0
    assert measure_value(df, _check(measure="max", column="score")) == 4.0
    assert measure_value(df, _check(measure="value", column="score", where={"id": "c"})) == 3.0
    with pytest.raises(ValueError, match="exactly one row"):
        measure_value(df, _check(measure="value", column="score", where={"group": "x"}))
    assert measure_value(df, _check(measure="max", column="score", where={"id": "b"})) is None
    with pytest.raises(KeyError):
        measure_value(df, _check(measure="max", column="nope"))


def test_items_measure_counts_list_entries(tmp_path):
    import numpy as np

    pd.DataFrame({
        "Name": ["corpus", "other", "empty"],
        "labels": [np.array(["a", "b", "c"]), ["d"], None],
        "title": ["t", "u", "v"],
    }).to_parquet(tmp_path / "codebook.parquet")
    df = read_check_store(tmp_path / "codebook.parquet")
    items = dict(store="codebook.parquet", measure="items", column="labels")
    assert measure_value(df, _check(**items, where={"Name": "corpus"})) == 3
    assert measure_value(df, _check(**items)) == 4
    assert measure_value(df, _check(**items, where={"Name": "empty"})) == 0
    with pytest.raises(ValueError, match="needs lists"):
        measure_value(df, _check(**{**items, "column": "title"}))
    result = evaluate_check(_check(**items, where={"Name": "corpus"}, expect=3), tmp_path)
    assert result["passed"] and result["value"] == 3


def test_read_check_store_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_check_store(tmp_path / "missing.csv")
    with pytest.raises(ValueError):
        read_check_store(tmp_path)
    (tmp_path / "odd.xyz").write_text("?")
    with pytest.raises(ValueError):
        read_check_store(tmp_path / "odd.xyz")


def test_evaluate_limits_and_tolerance(scores):
    ok = evaluate_check(_check(expect=4), scores)
    assert ok["passed"] and ok["value"] == 4 and ok["problems"] == []
    near = evaluate_check(_check(expect=4.2, tolerance=0.1), scores)
    assert near["passed"]
    far = evaluate_check(_check(expect=5, tolerance=0.1), scores)
    assert not far["passed"] and far["problems"]
    low = evaluate_check(_check(min=5), scores)
    high = evaluate_check(_check(max=3), scores)
    assert not low["passed"] and not high["passed"]
    accepted = evaluate_check(_check(max=3), scores, accept_reason="known")
    assert not accepted["passed"] and accepted["accepted"] == "known"
    # A reason on a passing check is not recorded.
    assert "accepted" not in evaluate_check(_check(max=10), scores, accept_reason="known")


def test_evaluate_max_change(scores):
    first = evaluate_check(_check(max_change=0.1), scores)
    assert first["passed"] and first["note"] == "no accepted run to compare with"
    same = evaluate_check(_check(max_change=0.1), scores, previous=4)
    assert same["passed"] and same["previous"] == 4
    moved = evaluate_check(_check(max_change=0.1), scores, previous=2)
    assert not moved["passed"]
    from_zero = evaluate_check(_check(max_change=10), scores, previous=0)
    assert not from_zero["passed"]


def test_evaluate_non_numeric_and_boolean_values(tmp_path):
    pd.DataFrame({"id": ["a"], "label": ["high"], "done": [True]}).to_csv(
        tmp_path / "labels.csv", index=False
    )

    def label(**kw):
        return _check(store="labels.csv", measure="value", column="label", **kw)

    text = evaluate_check(label(expect=1, source="hand-labelled"), tmp_path)
    assert text["source"] == "hand-labelled"
    assert text["problems"] == ["value 'high' is not a number"]
    changed = evaluate_check(label(max_change=0.1), tmp_path, previous=1)
    assert changed["problems"] == ["value 'high' is not a number"]
    done = evaluate_check(
        _check(store="labels.csv", measure="value", column="done", expect=1), tmp_path
    )
    assert done["passed"] and done["value"] is True


def test_evaluate_reports_measuring_problems(scores):
    missing = evaluate_check(_check(store="gone.csv", min=1), scores)
    assert not missing["passed"] and "could not measure" in missing["problems"][0]
    column = evaluate_check(_check(measure="max", column="nope", min=1), scores)
    assert not column["passed"] and "could not measure" in column["problems"][0]


# ---------------------------------------------------------------------------
# Runs: stop, warn, accept, max_change baseline
# ---------------------------------------------------------------------------

def test_failed_stop_check_keeps_output_and_does_not_open_next_stage(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3, "on_fail": "stop"}])
    events = []
    result = _run(root, on_event=lambda e, info: events.append((e, dict(info))))
    assert result.state == "failed" and not result.ok
    assert "row_count" in result.error and "01_copy" in result.error
    assert (root / "a.csv").exists()
    assert not (root / "b.csv").exists()
    assert [s.id for s in result.stages] == ["01_copy"]
    assert result.stages[0].checks[0]["value"] == 2
    assert result.accepted is False
    assert any(e == "checks_finished" for e, _ in events)

    record = RunRecord.load(root, result.run_id)
    assert record.data["accepted"] is False
    [stage] = [s for s in record.data["stages"] if s["id"] == "01_copy"]
    assert stage["checks"][0]["passed"] is False


def test_accepting_a_stop_check_lets_the_run_continue(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3, "on_fail": "stop"}])
    result = _run(root, accept={"row_count": "one item withdrawn"})
    assert result.ok and result.accepted is True
    assert (root / "b.csv").exists()
    assert result.stages[0].checks[0]["accepted"] == "one item withdrawn"


def test_warn_check_continues_but_run_is_not_accepted(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3}])
    result = _run(root)
    assert result.ok and result.accepted is False
    assert (root / "b.csv").exists()


def test_accept_naming_no_check_is_refused_before_running(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "min": 1}])
    with pytest.raises(PipelineRunError, match="names no check"):
        _run(root, accept={"nope": "x"})
    assert not (root / "a.csv").exists()


def test_bad_checks_spec_fails_planning(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS}])
    with pytest.raises(PipelineRunError, match="01_copy"):
        plan_run(root)


def test_only_accepted_runs_become_the_max_change_baseline(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "max_change": 0}])

    first = _run(root)
    assert first.accepted is True
    assert first.stages[0].checks[0]["note"] == "no accepted run to compare with"

    _write_items(root, 3)
    second = _run(root)
    assert second.accepted is False
    assert second.stages[0].checks[0]["previous"] == 2

    # The unaccepted second run is not the baseline: still compared with 2.
    third = _run(root)
    assert third.stages[0].checks[0]["previous"] == 2
    assert third.accepted is False
    assert latest_accepted_value(root, "01_copy", "row_count") == 2

    fourth = _run(root, accept={"row_count": "added a third item"})
    assert fourth.accepted is True
    assert latest_accepted_value(root, "01_copy", "row_count") == 3

    fifth = _run(root)
    assert fifth.stages[0].checks[0]["previous"] == 3
    assert fifth.accepted is True

    assert latest_accepted_value(root, "01_copy", "row_count", variant="other") is None
    assert latest_accepted_value(root, "01_copy", "row_count", exclude_run=fifth.run_id) == 3
    latest = latest_stage_checks(root, "01_copy")
    assert latest["run_id"] == fifth.run_id and latest["accepted"] is True
    assert latest_stage_checks(root, "02_more") is None


def test_run_summaries_ignore_unreadable_files(tmp_path):
    runs = tmp_path / "_runs"
    (runs / "bad").mkdir(parents=True)
    (runs / "bad" / "run.yml").write_text(": [", encoding="utf-8")
    (runs / "list").mkdir()
    (runs / "list" / "run.yml").write_text("- 1\n", encoding="utf-8")
    assert latest_stage_checks(tmp_path, "s") is None
    assert latest_accepted_value(tmp_path / "none", "s", "c") is None


def test_run_summaries_skip_stages_and_checks_that_do_not_match(tmp_path):
    run = tmp_path / "_runs" / "r1"
    run.mkdir(parents=True)
    summary = {
        "run_id": "r1", "started_at": "2026-01-01T00:00:00Z", "accepted": True, "variant": None,
        "stages": [
            "not a stage",
            {"id": "other", "checks": [{"name": "c", "value": 1}]},
            {"id": "s", "checks": ["not a check", {"name": "d", "value": 2}]},
        ],
    }
    (run / "run.yml").write_text(yaml.safe_dump(summary), encoding="utf-8")
    assert latest_accepted_value(tmp_path, "s", "c") is None
    assert latest_accepted_value(tmp_path, "s", "d") == 2
    assert latest_stage_checks(tmp_path, "s")["run_id"] == "r1"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cli(args, capsys):
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--yes", *args])
    out = capsys.readouterr()
    return exc.value.code, out.out, out.err


def test_cli_text_reports_checks_and_acceptance(tmp_path, capsys):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3, "on_fail": "stop"}])
    code, out, _ = _cli(["--root", str(root)], capsys)
    assert code != 0
    assert "row_count" in out and "FAILED" in out
    assert "--accept" in out

    code, out, _ = _cli(["--root", str(root), "--accept", "row_count: one withdrawn"], capsys)
    assert code == 0
    assert "accepted" in out and "one withdrawn" in out and "Accepted." in out


def test_cli_text_reports_passing_and_warning_checks(tmp_path, capsys):
    checks = [
        {**ROWS, "max_change": 0.5},
        {"name": "too_many", "store": "a.csv", "measure": "rows", "max": 1},
    ]
    root = _make_study(tmp_path / "study", checks)
    code, out, _ = _cli(["--root", str(root)], capsys)
    assert code == 0
    assert "check row_count: ok, rows = 2 [no accepted run to compare with]" in out
    assert "check too_many: warning, rows = 2 (2 is above 1)" in out
    assert "Not accepted" in out


def test_cli_json_includes_checks(tmp_path, capsys):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 2, "max_change": 0.5}])
    code, out, _ = _cli(["--root", str(root), "--format", "json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data["accepted"] is True
    [copy] = [s for s in data["stages"] if s["id"] == "01_copy"]
    assert copy["checks"][0]["name"] == "row_count"


def test_cli_accept_errors(tmp_path, capsys):
    root = _make_study(tmp_path / "study", [{**ROWS, "min": 1}])
    code, _, err = _cli(["--root", str(root), "--accept", "no reason"], capsys)
    assert code == 2 and "--accept" in err
    code, _, err = _cli(["--root", str(root), "--accept", "nope: x"], capsys)
    assert code == 2 and "nope" in err


# ---------------------------------------------------------------------------
# referia check
# ---------------------------------------------------------------------------

def _lint(tmp_path, checks, *, a_csv=True):
    root = _make_study(tmp_path / "study", checks)
    if a_csv:
        pd.DataFrame({"id": ["r0"], "copied": ["a-c"]}).to_csv(root / "a.csv", index=False)
    return _check_one(root / "01_copy.md", root)


def test_referia_check_accepts_valid_checks(tmp_path):
    result = _lint(tmp_path, [{**ROWS, "min": 1}, {
        "name": "none_missing", "store": "./a.csv", "measure": "missing",
        "column": "copied", "max": 0,
    }])
    assert result["ok"], result


def test_referia_check_reports_unknown_measure(tmp_path):
    result = _lint(tmp_path, [{**ROWS, "measure": "median", "min": 1}])
    assert not result["ok"] and result["category"] == "invalid_checks"
    assert "median" in result["error"]


def test_referia_check_refuses_duplicate_names(tmp_path):
    result = _lint(tmp_path, [{**ROWS, "min": 1}, {**ROWS, "max": 9}])
    assert not result["ok"] and result["category"] == "invalid_checks"
    assert "two checks are named" in result["error"]


def test_referia_check_reports_unknown_store(tmp_path):
    result = _lint(tmp_path, [{**ROWS, "store": "elsewhere.csv", "min": 1}])
    assert not result["ok"] and result["category"] == "unknown_check_store"
    assert "a.csv" in result["suggested_fix"]


def test_referia_check_reports_unknown_column(tmp_path):
    result = _lint(tmp_path, [{
        "name": "n", "store": "a.csv", "measure": "max", "column": "nope", "min": 1,
        "where": {"also_nope": 1},
    }])
    assert not result["ok"] and result["category"] == "unknown_check_column"
    assert "nope" in result["error"] and "also_nope" in result["error"]


def test_referia_check_skips_columns_when_store_not_written(tmp_path):
    result = _lint(tmp_path, [{
        "name": "n", "store": "a.csv", "measure": "max", "column": "nope", "min": 1,
    }], a_csv=False)
    assert result["ok"], result


def test_referia_check_warns_when_store_unreadable(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "min": 1}])
    (root / "a.csv").write_bytes(b"\x00\xff\x00")
    result = _check_one(root / "01_copy.md", root)
    assert result["ok"]


# ---------------------------------------------------------------------------
# Inheritance
# ---------------------------------------------------------------------------

def test_checks_are_never_inherited(tmp_path):
    parent, plain, reuse, own = (tmp_path / n for n in ("parent", "plain", "reuse", "own"))
    for d in (parent, plain, reuse, own):
        d.mkdir()
    (parent / "items.yml").write_text("- id: r1\n", encoding="utf-8")
    (parent / "_referia.yml").write_text(
        "referia_config_version: 2\n"
        "input:\n  type: local\n  index: id\n  filename: items.yml\n"
        "checks:\n  - name: parent_rows\n    store: items.yml\n    measure: rows\n    min: 1\n",
        encoding="utf-8",
    )
    (plain / "_referia.yml").write_text(
        "referia_config_version: 2\ninherit:\n  directory: ../parent\n", encoding="utf-8"
    )
    (reuse / "_referia.yml").write_text(
        "referia_config_version: 2\ninherit:\n  directory: ../parent\n"
        "  reuse: [checks]\n  append: [checks]\n",
        encoding="utf-8",
    )
    (own / "_referia.yml").write_text(
        "referia_config_version: 2\ninherit:\n  directory: ../parent\n  append: [checks]\n"
        "checks:\n  - name: own_rows\n    store: items.yml\n    measure: rows\n    min: 1\n",
        encoding="utf-8",
    )

    def load(d):
        return Interface.from_file(user_file=["_referia.yml"], directory=str(d), unbounded_paths=True)

    assert load(parent)["checks"][0]["name"] == "parent_rows"
    assert "checks" not in load(plain)
    assert "checks" not in load(reuse)
    assert [c["name"] for c in load(own)["checks"]] == ["own_rows"]


# ---------------------------------------------------------------------------
# Web
# ---------------------------------------------------------------------------

def test_stage_checks_panel_rendering():
    assert render_stage_checks_panel(None) == ""
    assert render_stage_checks_panel({"checks": []}) == ""
    passed = render_stage_checks_panel({
        "run_id": "r1", "started_at": "2026-12-24T10:00:00Z", "accepted": True,
        "checks": [{"name": "n", "measure": "rows", "value": 2, "passed": True}],
    })
    assert "all 1 passed" in passed and "accepted" in passed and " open" not in passed
    failed = render_stage_checks_panel({
        "run_id": "r2", "accepted": False,
        "checks": [
            {"name": "s", "measure": "rows", "value": 2, "passed": False, "on_fail": "stop",
             "problems": ["2 is not 3"]},
            {"name": "w", "measure": "rows", "value": 2, "passed": False, "on_fail": "warn",
             "note": "no accepted run to compare with"},
            {"name": "a", "measure": "rows", "value": 2, "passed": False, "accepted": "known"},
        ],
    })
    assert "3 of 3 did not pass" in failed and " open" in failed
    assert "check-failed" in failed and "check-warning" in failed and "check-accepted" in failed
    assert "2 is not 3" in failed and "Reason: known" in failed


def test_stage_page_shows_latest_check_results(tmp_path):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3}])
    _run(root)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app) as client:
        page = client.get("/").text
    assert "stage-checks" in page and "row_count" in page and "did not pass" in page

    app = create_app(user_file="02_more.md", directory=str(root))
    with TestClient(app) as client:
        assert "stage-checks" not in client.get("/").text


class _FakeProc:
    def poll(self):
        return 0


def test_run_button_status_lists_failed_checks(tmp_path, monkeypatch):
    root = _make_study(tmp_path / "study", [{**ROWS, "expect": 3, "on_fail": "stop"}], run_button=True)
    result = _run(root)
    monkeypatch.setattr(run_routes, "spawn_run_process", lambda cmd, log: _FakeProc())
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app) as client:
        done = client.post("/run-pipeline/run/status", data={"run_id": result.run_id}).text
    assert "Checks that did not pass" in done and "01_copy: row_count failed" in done
    assert run_routes._failed_checks_html(root, "no-such-run") == ""
