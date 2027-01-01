"""A result made from an input that is now empty is cleared when a check marked its row."""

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
from referia.assess.runner import plan_populate_button, run_populate_all_rows, run_populate_step_batch
from referia.cli import main
from referia.web.app import create_app
from referia.web.run_routes import _old_rows_html, _plan_html

CODE = '''\
from vongole import Spec
from vongole.candidates import candidate

CALLS = []


@candidate("make_result", Spec(inputs={"inp": "str"}, outputs="any", effect="external"))
def make_result(inp=""):
    CALLS.append(inp)
    if inp == "bad":
        raise ValueError("no")
    return inp.upper(), inp


@candidate("check_current", Spec(
    inputs={"inp": "str", "made_from": "str", "again": "any"}, outputs="bool", effect="EFFECT"))
def check_current(inp="", made_from="", again=False):
    """Marks a row whose result was made from another input, and keeps a tick made by hand."""
    CHECK
    made_from = made_from if isinstance(made_from, str) and made_from not in ("nan", "None") else ""
    return str(again) == "True" or made_from != (inp or "")
'''

# index: (input now, stored result, input it was made from, box as saved)
ROWS = {
    "r0": ("a", "X", "x", False),        # input changed: run again
    "r1": ("", "OLD", "b", False),       # input now empty, marked by the check: clear
    "r2": ("", "typed", None, True),     # input empty, ticked by hand: keep
    "r3": ("", None, None, False),       # nothing to do
    "r4": ("c", "C", "c", False),        # current
}


def _forget() -> None:
    from vongole.candidates import clear_candidates

    clear_candidates()
    for name in list(sys.modules):
        if name.split(".")[0] == "_compute":
            del sys.modules[name]


@pytest.fixture
def make(tmp_path, monkeypatch):
    """Build a one-stage study; returns its root."""
    monkeypatch.setattr(sys, "path", list(sys.path))

    def _make(rows=ROWS, *, layout="inline_list", check=True, effect="pure", check_body="pass", **args) -> Path:
        root = tmp_path.resolve() / "study"
        (root / "_compute").mkdir(parents=True)
        (root / "_compute" / "__init__.py").write_text(
            CODE.replace("EFFECT", effect).replace("CHECK", check_body))
        (root / "items.json").write_text(
            json.dumps([{"id": i, "inp": r[0]} for i, r in rows.items()]))
        pd.DataFrame(
            [{"id": i, "result": r[1], "made_from": r[2], "again": r[3]} for i, r in rows.items()]
        ).to_csv(root / "out.csv", index=False)
        meta = {
            "layout": "referia", "referia_config_version": 1, "title": "Stage",
            "input": {"type": "json", "filename": "items.json", "index": "id"},
            "output": {"type": "csv", "filename": "out.csv", "index": "id",
                       "columns": ["result", "made_from", "again"]},
            "display": {"layout": layout},
            "review": [
                {"type": "Textarea", "field": "result"},
                {"type": "Textarea", "field": "made_from"},
                {"type": "Checkbox", "field": "again"},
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
        if check:
            meta["compute"] = [{
                "function": "check_current", "field": "again", "refresh": True,
                "row_args": {"inp": "inp", "made_from": "made_from", "again": "again"},
            }]
        (root / "01_stage.md").write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n")
        return root

    _forget()
    yield _make
    _forget()


def _open(root):
    reviewer = open_stage_reviewer(root / "01_stage.md", root, compute_profile="development")
    return reviewer, reviewer.resolve_execute_specs()[0]


def _calls() -> list[str]:
    return sys.modules["_compute"].CALLS


def _saved(root) -> dict[str, tuple]:
    frame = pd.read_csv(root / "out.csv", index_col="id").astype(object)
    frame = frame.where(frame.notna(), None)
    return {i: (r["result"], r["made_from"], str(r["again"]) == "True") for i, r in frame.iterrows()}


def _run(root, **kw):
    events = []
    result = execute_run(plan_run(root, compute_profile="development", **kw), snapshot=False,
                         compute_profile="development", on_event=lambda e, i: events.append((e, i)))
    return result, events


@pytest.mark.parametrize("refresh", [False, True])
@pytest.mark.parametrize("concurrency", [1, 4])
def test_a_run_clears_what_the_check_marked_and_keeps_what_a_person_ticked(make, refresh, concurrency):
    root = make(concurrency=concurrency)
    result, _ = _run(root, refresh=refresh)
    assert result.state == "completed"
    assert _saved(root) == {
        "r0": ("A", "a", False),
        "r1": (None, None, False),
        "r2": ("typed", None, True),
        "r3": (None, None, False),
        "r4": ("C", "c", False),
    }
    assert sorted(_calls()) == (["a", "c"] if refresh else ["a"])
    stage = result.stages[0]
    assert (stage.n_ok, stage.n_cleared) == ((2 if refresh else 1), 1)
    assert len(stage.warnings) == 1 and "r2" in stage.warnings[0]


def test_a_second_run_has_nothing_more_to_clear(make):
    root = make()
    _run(root)
    result, _ = _run(root)
    assert (result.stages[0].n_ok, result.stages[0].n_cleared) == (0, 0)
    assert _saved(root)["r1"] == (None, None, False)


def test_a_run_that_only_clears_is_saved(make):
    root = make({"r1": ROWS["r1"]})
    result, _ = _run(root)
    assert result.stages[0].n_cleared == 1 and _calls() == []
    assert _saved(root) == {"r1": (None, None, False)}


def test_every_batch_is_run_when_rows_are_cleared(make):
    rows = {f"c{i}": ROWS["r1"] for i in range(5)} | {f"n{i}": ROWS["r0"] for i in range(5)}
    root = make(rows, batch=2)
    reviewer, spec = _open(root)
    out = run_populate_all_rows(reviewer, "_go", spec)
    assert (out.n_ok, len(out.cleared), out.n_skipped) == (5, 5, 5)
    assert all(v[2] is False for v in _saved(root).values())


def test_the_plan_counts_without_changing_or_calling_anything(make):
    root = make()
    reviewer, spec = _open(root)
    before = reviewer._data.to_pandas().copy() if hasattr(reviewer._data, "to_pandas") else None
    plan = plan_populate_button(reviewer, "_go", spec)
    assert plan.indices_to_run == ["r0"]
    assert (plan.to_clear, plan.kept, plan.n_empty_inputs) == (["r1"], ["r2"], 1)
    assert _calls() == []
    reviewer.set_index("r1")
    assert reviewer.get_value("result") == "OLD"
    if before is not None:
        pd.testing.assert_frame_equal(before, reviewer._data.to_pandas())


def test_a_refresh_plan_keeps_an_unticked_result_with_no_input(make):
    root = make({"r5": ("", "typed", None, False)})
    reviewer, spec = _open(root)
    assert plan_populate_button(reviewer, "_go", spec).kept == []
    plan = plan_populate_button(reviewer, "_go", spec, force_refresh=True)
    assert (plan.to_clear, plan.kept) == ([], ["r5"])


@pytest.mark.parametrize("options", [
    {"check": False},
    {"effect": "external"},
    {"check_body": "raise ValueError('cannot tell')"},
])
def test_a_result_is_kept_when_the_check_cannot_say(make, options):
    """No check, a check that calls a service, and a check that fails all leave the result."""
    root = make({"r1": ("", "OLD", "b", True)}, **options)
    if options.get("check_body"):
        text = (root / "01_stage.md").read_text()
        (root / "01_stage.md").write_text(text.replace("  refresh: true\n  row_args:\n    inp: inp\n    made_from",
                                                       "  refresh: true\n  on_error: empty\n  row_args:\n    inp: inp\n    made_from"))
    reviewer, spec = _open(root)
    reviewer.set_index("r1")
    reviewer.set_value("again", True)
    out = run_populate_all_rows(reviewer, "_go", spec)
    assert (out.cleared, out.kept) == ([], ["r1"])
    assert reviewer.get_value("result") == "OLD"


def test_a_corpus_button_is_never_cleared(make):
    root = make({"r1": ROWS["r1"]}, grain="corpus")
    reviewer, spec = _open(root)
    out = run_populate_all_rows(reviewer, "_go", spec)
    assert out.cleared == []
    assert _saved(root)["r1"][0] == "OLD"


def test_a_partly_cleared_row_is_finished(make):
    """The target is already empty, but another field still holds the old result."""
    root = make({"r1": ("", None, "b", False)})
    _run(root)
    assert _saved(root) == {"r1": (None, None, False)}


def test_rows_still_marked_are_a_warning_and_failures_are_not_repeated(make):
    root = make({"r6": ("", None, None, True), "r7": ("bad", "X", "x", False)})
    plan = plan_run(root, compute_profile="development")
    result = execute_run(plan, snapshot=False, compute_profile="development", allow_partial=True)
    assert result.state == "partial"
    (warning,) = result.stages[0].warnings
    assert "still marked" in warning and "r6" in warning and "r7" not in warning


def test_records_and_overview_hold_the_counts(make):
    root = make()
    result, events = _run(root)
    record = yaml.safe_load((root / "_runs" / result.run_id / "run.yml").read_text())
    button = record["stages"][0]["buttons"][0]
    assert (button["rows_ok"], button["rows_cleared"], button["rows_kept"]) == (1, 1, 1)
    assert button["rows_total"] == button["rows_run"] + button["rows_skipped"] + button["rows_cleared"]
    assert "typed" not in json.dumps(record) and "OLD" not in json.dumps(record)
    (finished,) = [i for e, i in events if e == "button_finished"]
    assert finished["n_cleared"] == 1
    assert "out of date" in json.dumps(pipeline_state(root), default=str)


def test_the_command_reports_cleared_and_kept_rows(make, capsys):
    root = make()
    base = ["run", "--root", str(root), "--compute-profile", "development"]
    with pytest.raises(SystemExit) as done:
        main([*base, "--dry-run"])
    assert done.value.code == 0
    text = capsys.readouterr().out
    assert "1 to clear" in text and "WARNING" in text and "r2" in text
    with pytest.raises(SystemExit):
        main([*base, "--dry-run", "--format", "json"])
    (button,) = json.loads(capsys.readouterr().out)["stages"][0]["buttons"]
    assert (button["n_to_clear"], button["n_kept"]) == (1, 1)
    with pytest.raises(SystemExit) as done:
        main([*base, "--yes"])
    assert done.value.code == 0
    text = capsys.readouterr().out
    assert "1 cleared" in text and "WARNING" in text and "r2" in text


# -- the page ----------------------------------------------------------------


def _client(root) -> TestClient:
    return TestClient(create_app(user_file="01_stage.md", directory=str(root), compute_profile="development", project_root=str(root)))


def _post(client, url, index=None):
    return client.post(url, data={"index": index} if index else {})


@pytest.mark.parametrize("layout", ["inline_list", "side_by_side"])
def test_the_row_button_clears_a_marked_row_and_keeps_a_ticked_one(make, layout):
    root = make({"r1": ROWS["r1"], "r2": ROWS["r2"]}, layout=layout)
    with _client(root) as client:
        page = client.get("/").text
        assert "No points to classify" not in page
        response = _post(client, "/populate/_go", "r1")
        assert response.status_code == 200
        assert "cleared" in response.text.lower() and _calls() == []
        again = _post(client, "/populate/_go", "r1")
        assert "already" in again.text.lower() or "No points" in again.text


def test_the_row_button_keeps_a_result_ticked_by_hand(make):
    root = make({"r2": ROWS["r2"]})
    with _client(root) as client:
        response = _post(client, "/populate/_go", "r2")
        assert "status-warning" in response.text and "kept" in response.text
        assert _calls() == []


def test_populate_all_on_the_page_reports_cleared_and_kept_rows(make):
    root = make()
    with _client(root) as client:
        response = _post(client, "/populate-all/_go")
        assert response.status_code == 200
        assert "1 cleared" in response.text and "kept" in response.text
        saved = _saved(root)
        assert saved["r1"] == (None, None, False) and saved["r2"][0] == "typed"


def test_cleared_rows_are_counted_over_every_batch(make):
    root = make({"r1": ROWS["r1"], "n0": ROWS["r0"], "n1": ROWS["r0"]}, batch=1)
    with _client(root) as client:
        texts = [_post(client, "/populate-all/_go").text for _ in range(2)]
        assert all("1 cleared" in t for t in texts)


def test_a_step_reports_cleared_rows_as_skipped_for_the_page_total(make):
    root = make()
    reviewer, spec = _open(root)
    step = run_populate_step_batch(reviewer, "_go", spec)
    assert step.n_ok + step.n_skipped == step.n_total
    assert step.cleared == ["r1"] and step.n_classified == 2


def test_the_button_works_when_it_requires_the_input_that_is_now_empty(make):
    root = make({"r1": ROWS["r1"]}, requires="inp")
    with _client(root) as client:
        assert "Extract this row first" not in client.get("/").text
        assert "Cleared" in _post(client, "/populate/_go", "r1").text


def test_a_box_with_the_name_of_a_compute_setting(make):
    """``refresh`` is also a key of every compute entry."""
    root = make()
    page = root / "01_stage.md"
    page.write_text(page.read_text().replace(": again", ": refresh").replace("- again", "- refresh"))
    (root / "out.csv").write_text((root / "out.csv").read_text().replace("again", "refresh"))
    reviewer, spec = _open(root)
    plan = plan_populate_button(reviewer, "_go", spec)
    assert (plan.to_clear, plan.kept) == (["r1"], ["r2"])


def test_the_run_page_shows_cleared_and_kept_rows(make):
    root = make()
    text = _plan_html(plan_run(root, compute_profile="development"), "run")
    assert "1 to clear" in text and "r2" in text
    result, _ = _run(root)
    text = _old_rows_html(root, result.run_id)
    assert "1 row(s) cleared" in text and "the result was kept" in text
