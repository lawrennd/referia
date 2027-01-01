"""A run preview counts every external call, and says when one is not known."""

from __future__ import annotations

import json

import pytest

from referia.assess import pipeline_run as pr
from referia.assess.pipeline_run import open_stage_reviewer, plan_run
from referia.assess.runner import (
    LOCAL_BUILTIN_FUNCTIONS,
    compute_functions_with_unknown_effect,
    populate_compute_effects,
)
from referia.cli import main
from referia.web.run_routes import _plan_html

from test_cip002d_pipeline_run import _button, _make_study, _write_stage


@pytest.fixture(scope="module")
def reviewer(tmp_path_factory):
    root = _make_study(tmp_path_factory.mktemp("registry") / "study")
    return open_stage_reviewer(root / "01_copy.md", root)


def _with_args(root, function_args, function="word_count"):
    """Give ``01_copy``'s button *function* and *function_args*."""
    button = _button("_copy", "copied", "{{ x }}", "src", function=function)
    button["args"]["compute"]["function_args"] = function_args
    _write_stage(root, "01_copy", {
        "input": {"type": "json", "filename": "items.json", "index": "id"},
        "output": {"type": "csv", "filename": "a.csv", "index": "id", "columns": ["copied"]},
        "review": [{"type": "Textarea", "field": "copied"}, button],
        "execute": ["_copy"],
    })
    return root


@pytest.mark.parametrize("step, effects, unknown", [
    ({"function": "word_count"}, {"pure"}, []),
    ({"function": "word_count", "function_args": {"text": "llm_embed"}}, {"pure", "external"}, []),
    ({"function": "render_liquid"}, {"unknown"}, ["render_liquid"]),
    ({"function": "word_count", "function_args": {"text": "today"}}, {"pure", "unknown"}, ["today"]),
    ({"function": "{{ chosen }}"}, {"unknown"}, ["{{ chosen }}"]),
    ({"function": "word_count", "function_args": {"text": "{f}"}}, {"pure", "unknown"}, ["{f}"]),
    ({"function": "llm_not_declared"}, {"external"}, []),
    ({"field": "x"}, set(), []),
])
def test_effects_of_a_step(reviewer, step, effects, unknown):
    assert populate_compute_effects(reviewer, step) == effects
    assert compute_functions_with_unknown_effect(reviewer, step) == unknown


def test_every_function_is_named_once_over_all_steps(reviewer):
    steps = [{"function": "today"}, {"function": "render_liquid"}, {"function": "today"}]
    assert compute_functions_with_unknown_effect(reviewer, steps) == ["today", "render_liquid"]


def test_the_known_local_functions_are_those_that_declare_nothing(reviewer):
    """Fails when lynguine adds a function with no effect, or declares one of these."""
    registry = reviewer._data._compute._compute_functions_list()
    assert {e["name"] for e in registry if not e.get("effect")} == LOCAL_BUILTIN_FUNCTIONS


def test_a_service_given_as_an_argument_is_counted_and_confirmed(tmp_path):
    root = _with_args(_make_study(tmp_path / "study"), {"text": "llm_embed"})
    plan = plan_run(root)
    assert plan.stages[0].n_external_rows == 2 and plan.needs_confirmation


def test_unknown_rows_are_counted_apart_and_not_confirmed(tmp_path):
    plan = plan_run(_make_study(tmp_path / "study"))
    assert (plan.n_external_rows, plan.n_unknown_rows) == (0, 2)
    assert plan.needs_confirmation is False
    assert plan.unknown_effect_functions == {
        "01_copy": {"_copy": ["render_liquid"]},
        "02_more": {"_more": ["render_liquid"]},  # not counted: its input is not written yet
    }


def test_a_row_is_not_counted_as_both_external_and_unknown(tmp_path):
    root = _with_args(_make_study(tmp_path / "study"), {"template": "llm_embed"}, function="render_liquid")
    plan = plan_run(root)
    assert (plan.stages[0].n_external_rows, plan.stages[0].n_unknown_rows) == (2, 0)
    assert plan.unknown_effect_functions["01_copy"] == {"_copy": ["render_liquid"]}


@pytest.mark.parametrize("function, expected", [
    ("render_liquid", False), ("word_count", False), ("{{ chosen }}", True), ("llm_x", True)])
def test_a_stage_that_cannot_be_opened(reviewer, function, expected):
    meta = {"review": [_button("_go", "c", "t", "x", function=function)]}
    assert pr._raw_execute_may_be_external(meta, ["_go"], reviewer) is expected


def test_without_a_registry_a_function_may_be_external():
    meta = {"review": [_button("_go", "c", "t", "x", function="study_function")]}
    assert pr._raw_execute_may_be_external(meta, ["_go"], None) is True


def test_a_function_that_is_not_registered_is_reported_once(tmp_path):
    root = _make_study(tmp_path / "study", second_function="not_there")
    plan = plan_run(root)
    assert plan.unregistered_functions == {"02_more": {"_more": ["not_there"]}}
    assert "02_more" not in plan.unknown_effect_functions


def test_the_text_json_and_page_name_the_functions(tmp_path, capsys):
    root = _make_study(tmp_path / "study")
    with pytest.raises(SystemExit):
        main(["run", "--root", str(root), "--dry-run"])
    text = capsys.readouterr().out
    assert "_copy: 2 of 2 row(s) to run  [effect unknown: render_liquid]" in text
    assert "_more: effect unknown: render_liquid" in text
    assert "Rows calling an external service: 0" in text
    assert "Rows whose effect is not known: 2" in text

    with pytest.raises(SystemExit):
        main(["run", "--root", str(root), "--dry-run", "--format", "json"])
    out = json.loads(capsys.readouterr().out)
    assert (out["n_external_rows"], out["n_unknown_rows"]) == (0, 2)
    assert out["unknown_effect_functions"]["02_more"] == {"_more": ["render_liquid"]}
    (button,) = out["stages"][0]["buttons"]
    assert button["external"] is False and button["unknown_effects"] == ["render_liquid"]

    page = _plan_html(plan_run(root), "run")
    assert "[effect unknown: render_liquid]" in page
    assert "_more: effect unknown: render_liquid" in page
    assert "2 row(s) call functions that do not declare" in page


def test_a_preview_without_unknowns_says_nothing_about_them(tmp_path):
    from referia.cli import _format_run_plan

    plan = plan_run(_with_args(_make_study(tmp_path / "study"), {}), only="01_copy")
    assert "not known" not in _format_run_plan(plan)
    assert "do not declare" not in _plan_html(plan, "run")
