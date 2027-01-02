"""A run works out the top-level ``compute:`` for every record, whatever the layout.

Bug 2027-01-01_run-top-level-compute-first-record-only: outside an ``inline_list`` it was
worked out for the first record only, so a change to any other was not noticed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import execute_run, open_stage_reviewer, plan_run
from referia.assess.pipeline_state import pipeline_state
from referia.assess.runner import update_every_record
from referia.cli import main
from referia.web.app import create_app
from referia.web.run_routes import _plan_html

CODE = '''\
from vongole import Spec
from vongole.candidates import candidate

MADE, CHECKED, HOOKED = [], [], []


@candidate("make_result", Spec(inputs={"inp": "str"}, outputs="any", effect="pure"))
def make_result(inp=""):
    MADE.append(inp)
    return inp.upper(), inp


@candidate("check_current", Spec(
    inputs={"inp": "str", "made_from": "str"}, outputs="bool", effect="EFFECT"))
def check_current(inp="", made_from=""):
    CHECKED.append(inp)
    if inp == "bad":
        raise ValueError("cannot tell")
    return made_from != inp


@candidate("hook", Spec(inputs={"inp": "str"}, outputs="str", effect="pure"))
def hook(inp=""):
    HOOKED.append(inp)
    return inp
'''

LAYOUTS = ["side_by_side", "inline_list", None]
CHECK = {
    "function": "check_current", "field": "again", "refresh": True,
    "row_args": {"inp": "inp", "made_from": "made_from"},
}
STAMP = {"function": "today", "field": "seen"}


def _forget() -> None:
    from vongole.candidates import clear_candidates

    clear_candidates()
    for name in list(sys.modules):
        if name.split(".")[0] == "_compute":
            del sys.modules[name]


@pytest.fixture
def make(tmp_path, monkeypatch):
    """Build a one-stage study of three records, all up to date; returns its root."""
    monkeypatch.setattr(sys, "path", list(sys.path))

    def _make(*, layout="side_by_side", compute=(CHECK,), effect="pure", review=(), **args) -> Path:
        root = tmp_path.resolve() / "study"
        (root / "_compute").mkdir(parents=True)
        (root / "_compute" / "__init__.py").write_text(CODE.replace("EFFECT", effect))
        _inputs(root, r0="a", r1="b", r2="c")
        pd.DataFrame([
            {"id": i, "result": v.upper(), "made_from": v, "again": False, "seen": None, "note": None}
            for i, v in {"r0": "a", "r1": "b", "r2": "c"}.items()
        ]).to_csv(root / "out.csv", index=False)
        meta = {
            "layout": "referia", "referia_config_version": 1, "title": "Stage",
            "input": {"type": "json", "filename": "items.json", "index": "id"},
            "output": {"type": "csv", "filename": "out.csv", "index": "id",
                       "columns": ["result", "made_from", "again", "seen", "note"]},
            "compute": list(compute),
            "review": [
                {"type": "Textarea", "field": "result"},
                {"type": "Checkbox", "field": "again"},
                *review,
                {"type": "PopulateButton", "field": "_go", "args": {
                    "target": "result", "description": "Go", "all": True, "once": True,
                    "skip_empty": "inp", "refresh_if": "again",
                    "compute": {"function": "make_result", "field": ["result", "made_from"],
                                "row_args": {"inp": "inp"}, "refresh": True},
                    **args,
                }},
            ],
            "execute": ["_go"],
        }
        if layout:
            meta["display"] = {"layout": layout}
        (root / "01_stage.md").write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n")
        return root

    _forget()
    yield _make
    _forget()


def _inputs(root, **values) -> None:
    (root / "items.json").write_text(json.dumps([{"id": i, "inp": v} for i, v in values.items()]))


def _log(name) -> list[str]:
    return getattr(sys.modules["_compute"], name)


def _saved(root, column="result") -> dict:
    frame = pd.read_csv(root / "out.csv", index_col="id").astype(object)
    return frame.where(frame.notna(), None)[column].to_dict()


def _plan(root):
    return plan_run(root, compute_profile="development")


def _run(root, **kw):
    return execute_run(_plan(root), snapshot=False, compute_profile="development", **kw)


def _open(root):
    return open_stage_reviewer(root / "01_stage.md", root, compute_profile="development")


def _record(root, result) -> dict:
    return yaml.safe_load((root / "_runs" / result.run_id / "run.yml").read_text())["stages"][0]


@pytest.mark.parametrize("keep", [{"refresh": True}, {"refresh": False, "memo": "inputs"}])
@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_change_to_the_last_record_is_noticed(make, layout, keep):
    root = make(layout=layout, compute=[{**CHECK, **keep}])
    _inputs(root, r0="a", r1="b", r2="new")
    plan = _plan(root)
    (button,) = plan.stages[0].buttons
    assert button.indices_to_run == ["r2"]
    assert _log("MADE") == []
    result = _run(root)
    assert result.state == "completed"
    assert _log("MADE") == ["new"]
    assert _saved(root) == {"r0": "A", "r1": "B", "r2": "NEW"}
    assert _saved(root, "again") == {"r0": False, "r1": False, "r2": False}


@pytest.mark.parametrize("layout", LAYOUTS)
def test_each_record_is_checked_once(make, layout):
    root = make(layout=layout)
    reviewer = _open(root)
    update_every_record(reviewer)
    assert sorted(_log("CHECKED")) == ["a", "b", "c"]
    assert reviewer.get_index() == "r0"


def test_blanks_are_not_filled_in_for_records_that_nobody_opened(make):
    root = make(compute=[STAMP, CHECK])
    _inputs(root, r0="a", r1="b", r2="new")
    _run(root)
    seen = _saved(root, "seen")
    assert seen["r0"] and seen["r1"] is None and seen["r2"] is None
    assert _saved(root)["r2"] == "NEW"


def test_text_is_not_appended_to_records_that_nobody_opened(make):
    add = {"function": "hook", "field": "note", "refresh": True, "mode": "append", "row_args": {"inp": "inp"}}
    root = make(compute=[add])
    _run(root)
    assert _saved(root, "note") == {"r0": "a", "r1": None, "r2": None}


def test_pre_computes_do_not_run_for_the_other_records(make):
    root = make(review=[{"type": "precompute", "specifications": [
        {"function": "hook", "field": "note", "refresh": True, "row_args": {"inp": "inp"}}]}])
    reviewer = _open(root)
    before = list(_log("HOOKED"))
    update_every_record(reviewer)
    assert _log("HOOKED") == before and set(before) == {"a"}


def test_a_stage_with_only_corpus_buttons_covers_every_record(make):
    root = make(grain="corpus")
    _inputs(root, r0="a", r1="b", r2="new")
    _run(root)
    assert sorted(set(_log("CHECKED"))) == ["a", "b", "new"]
    assert _saved(root, "again")["r2"] is True


@pytest.mark.parametrize("partial", [False, True])
def test_a_record_that_fails_is_reported_and_the_others_still_run(make, partial):
    root = make()
    _inputs(root, r0="a", r1="bad", r2="new")
    plan = _plan(root)
    assert "r1" in plan.stages[0].compute_warnings[0]
    result = _run(root, allow_partial=partial)
    assert result.state == ("partial" if partial else "failed")
    stage = result.stages[0]
    assert stage.failures == {"compute": ["r1"]} and stage.n_fail == 1
    assert _saved(root) == {"r0": "A", "r1": "B", "r2": "NEW"}
    record = _record(root, result)
    assert record["compute"]["rows_failed"] == 1
    assert record["compute"]["errors"][0]["first"] == "r1"
    assert "1 row(s) failed" in json.dumps(pipeline_state(root), default=str)


def test_a_first_record_that_fails_is_named(make):
    root = make()
    _inputs(root, r0="bad", r1="b", r2="c")
    plan = _plan(root)
    assert "r0" in plan.stages[0].error
    with pytest.raises(ValueError):
        execute_run(plan, snapshot=False, compute_profile="development")
    (run,) = (root / "_runs").glob("*/run.yml")
    assert "r0" in yaml.safe_load(run.read_text())["error"]


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("bad", ["r0", "r2"])
def test_a_failure_stored_as_empty_is_a_warning(make, layout, bad):
    root = make(layout=layout, compute=[{**CHECK, "on_error": "empty"}])
    _inputs(root, **{"r0": "a", "r1": "b", "r2": "c", bad: "bad"})
    assert bad in _plan(root).stages[0].compute_warnings[0]
    result = _run(root)
    assert result.state == "completed"
    (warning,) = result.stages[0].warnings
    assert bad in warning and "check_current" in warning
    assert _record(root, result)["compute"]["rows_emptied"] == 1
    assert "could not be checked" in json.dumps(pipeline_state(root), default=str)


def test_an_external_entry_is_left_out_and_named(make):
    root = make(effect="external")
    _inputs(root, r0="a", r1="b", r2="new")
    plan = _plan(root)
    assert _log("CHECKED") == ["a"]  # the first record, when the stage is opened
    (warning,) = plan.stages[0].compute_warnings
    assert "check_current" in warning and "external" in warning
    assert warning in _plan_html(plan, "run")
    result = _run(root)
    assert result.state == "completed" and result.stages[0].warnings == [warning]
    assert set(_log("CHECKED")) == {"a"}
    assert _record(root, result)["compute"] == {"left_out": ["check_current"]}


def test_the_command_prints_and_lists_the_warnings(make, capsys):
    root = make()
    _inputs(root, r0="a", r1="b", r2="bad")
    base = ["run", "--root", str(root), "--compute-profile", "development"]
    with pytest.raises(SystemExit):
        main([*base, "--dry-run"])
    assert "WARNING: compute" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*base, "--dry-run", "--format", "json"])
    assert "r2" in json.loads(capsys.readouterr().out)["stages"][0]["compute_warnings"][0]
    with pytest.raises(SystemExit) as done:
        main([*base, "--yes"])
    assert done.value.code != 0
    assert "failed in 01_stage/compute: r2" in capsys.readouterr().out


def test_a_page_still_runs_only_the_record_that_is_opened(make):
    root = make()
    app = create_app(user_file="01_stage.md", directory=str(root),
                     compute_profile="development", project_root=str(root))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert set(_log("CHECKED")) == {"a"}


def test_a_stage_without_a_compute_needs_nothing(make):
    updates = update_every_record(_open(make(compute=[])))
    assert not (updates.failures or updates.emptied or updates.left_out)
