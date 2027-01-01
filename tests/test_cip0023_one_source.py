"""CIP-0023 Phase 3, step 8: checks and the older analysis take their values from the choices."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from referia.assess.choices import multiverse_grid
from referia.assess.compute.multiverse import KNOWN_AXIS_VALUES, run_analysis_multiverse
from referia.assess.pipeline_run import PipelineRunError, plan_run
from referia.assess.stage_checks import CheckSpecError, evaluate_check, expected_count, parse_checks
from referia.check import _check_one

CHOICES_PATH = "_data/10_multiverse/choices.yml"
CHOICES = {
    "choices": [
        {"id": "clusters", "kind": "branch", "stage": "01_arms", "parameter": "k",
         "values": [{"value": 60, "name": "k60"}, {"value": 75}, {"value": 90, "name": "k90"}]},
        {"id": "threshold", "kind": "within", "stage": "01_arms", "parameter": "thresholds",
         "primary": 0.5, "values": [{"value": 0.4}, {"value": 0.5}]},
    ],
    "products": {"cross": {"choices": ["clusters", "threshold"], "results_each": 2}},
}


@pytest.fixture
def study(tmp_path):
    """One stage that has saved 12 results, 4 of them in each of 3 branches."""
    (tmp_path / CHOICES_PATH).parent.mkdir(parents=True)
    _choose(tmp_path, CHOICES)
    _save(tmp_path, n=12)
    return tmp_path


def _choose(root, choices):
    (root / CHOICES_PATH).write_text(yaml.safe_dump(choices, sort_keys=False))


def _save(root, **values):
    (root / "_data").mkdir(exist_ok=True)
    (root / "_data/out.csv").write_text(f"{','.join(values)}\n{','.join(map(str, values.values()))}\n")


def _spec(**expect_from):
    return {"name": "results", "store": "_data/out.csv", "measure": "value", "column": "n",
            "on_fail": "stop", "expect_from": {"choices": CHOICES_PATH, **expect_from}}


def _check(**expect_from):
    return parse_checks([_spec(**expect_from)])[0]


# --- expect_from ------------------------------------------------------------


@pytest.mark.parametrize("source, expected", [
    ({"product": "cross"}, 12),
    ({"product": "cross", "per": "branch"}, 4),
    ({"count": "branches"}, 3),
])
def test_counts_come_from_the_choices(study, source, expected):
    assert expected_count(_check(**source), study) == expected


def test_the_result_keeps_the_number_and_where_it_came_from(study):
    result = evaluate_check(_check(product="cross"), study)
    assert result["passed"] and result["expect"] == 12
    assert result["expect_from"] == {"choices": CHOICES_PATH, "product": "cross"}
    _save(study, n=11)
    result = evaluate_check(_check(product="cross"), study)
    assert not result["passed"] and result["problems"] == ["11 is not 12"]


def test_choosing_another_value_changes_what_is_expected(study):
    more = yaml.safe_load(yaml.safe_dump(CHOICES))
    more["choices"][0]["values"].append({"value": 105, "name": "k105"})
    _choose(study, more)
    assert evaluate_check(_check(product="cross"), study)["problems"] == ["12 is not 16"]
    _save(study, n=16)
    assert evaluate_check(_check(product="cross"), study)["passed"]


def test_a_variant_uses_the_primary_studys_choices(study):
    folder = study / "_variants" / "k60"
    folder.mkdir(parents=True)
    (folder / "variant.yml").write_text("name: k60\n")
    _save(folder, n=4)
    assert evaluate_check(_check(product="cross", per="branch"), folder)["passed"]


def test_a_written_expect_is_unchanged(study):
    check = parse_checks([{**_spec(product="cross"), "expect_from": None, "expect": 12}])[0]
    assert expected_count(check, study) == 12
    assert "expect_from" not in evaluate_check(check, study)


def test_unusable_choices_fail_the_check_but_keep_the_measure(study):
    result = evaluate_check(_check(product="other"), study)
    assert result["value"] == 12 and not result["passed"] and "expect" not in result
    assert "has no product 'other'; it has cross" in result["problems"][0]
    _choose(study, {"choices": []})
    assert "at least one choice" in evaluate_check(_check(product="cross"), study)["problems"][0]
    (study / CHOICES_PATH).unlink()
    assert "does not exist" in evaluate_check(_check(product="cross"), study)["problems"][0]


@pytest.mark.parametrize("change, message", [
    ({"expect": 12}, "both expect and expect_from"),
    ({"tolerance": 0.1}, "tolerance needs expect"),
    ({"expect_from": "choices.yml"}, "must name the choices file"),
    ({"expect_from": {"product": "cross"}}, "needs choices"),
    ({"expect_from": {"choices": "c.yml"}}, "either product, or count"),
    ({"expect_from": {"choices": "c.yml", "product": "a", "count": "branches"}}, "either product, or count"),
    ({"expect_from": {"choices": "c.yml", "count": "stages"}}, "count must be branches"),
    ({"expect_from": {"choices": "c.yml", "product": "a", "per": "stage"}}, "per must be branch"),
    ({"expect_from": {"choices": "c.yml", "count": "branches", "per": "branch"}}, "needs a product"),
    ({"expect_from": {"choices": "c.yml", "product": 3}}, "product must be text"),
    ({"expect_from": {"choices": "c.yml", "product": "a", "times": "2"}}, "unknown key.*times"),
    ({"expect_from": None}, "or expect_from"),
])
def test_bad_specs_are_refused(change, message):
    with pytest.raises(CheckSpecError, match=message):
        parse_checks([{**_spec(product="cross"), **change}])


def _write_stage(root: Path, check: dict) -> Path:
    meta = {"layout": "referia", "title": "Arms", "checks": [check],
            "output": {"type": "csv", "directory": "_data", "filename": "out.csv", "index": "n"}}
    path = root / "01_arms.md"
    path.write_text(f"---\n{yaml.safe_dump(meta)}---\n")
    return path


def test_a_run_is_refused_before_it_starts(study):
    _write_stage(study, _spec(product="cross"))
    assert plan_run(study, only="01_arms").stages[0].checks[0].expect_from["product"] == "cross"
    _write_stage(study, _spec(product="other"))
    with pytest.raises(PipelineRunError, match="01_arms: check 'results': .*no product 'other'"):
        plan_run(study, only="01_arms")


def test_referia_check_reports_a_product_that_is_not_there(study):
    assert _check_one(_write_stage(study, _spec(product="cross")), study)["ok"]
    found = _check_one(_write_stage(study, _spec(product="other")), study)
    assert not found["ok"]
    assert "no product 'other'" in str(found)


# --- values for the older analysis ------------------------------------------


def _points():
    rows = []
    for i, (fmt, basis) in enumerate([
        ("chatbot", "principle"), ("chatbot", "others_experience"),
        ("workshop", "personal_experience"), ("workshop", "others_experience"),
    ]):
        for rnd in ("autumn_2025", "spring_2026", "pilot"):
            rows.append({
                "format": fmt, "doc_id": f"{rnd}-{i}", "basis": basis, "round": rnd,
                "session_type": "breakout", "quote_support": 1.0, "unit_id": f"{rnd}-{i}::c0003",
                "extract_text": "Speaker 2: a line", "lens": "T0",
            })
    return rows


def _n(**kwargs):
    return run_analysis_multiverse(_points(), n_jsd_shuffles=0, **kwargs)[2]


def test_default_values_are_unchanged():
    assert _n() == 216
    assert _n(axis_values={k: list(v) for k, v in KNOWN_AXIS_VALUES.items()}) == 216
    assert run_analysis_multiverse(_points(), n_jsd_shuffles=3) == run_analysis_multiverse(
        _points(), n_jsd_shuffles=3, axis_values={})


def test_chosen_values_replace_the_defaults():
    assert _n(axis_values={"thresholds": [0.8, 0.85]}) == 144
    assert _n(axis_values={"rounds": ["pooled", "pilot"]}) == 144
    assert _n(axis_values={"weightings": ["each document equal"]}) == 108


def test_an_axis_that_is_off_keeps_one_value():
    assert _n(axis_values={"thresholds": [0.8, 0.85]}, axis_thresholds=False) == 72


def test_values_from_a_choices_file_can_be_passed_on():
    grid = multiverse_grid({"choices": [
        {"id": "thresholds", "kind": "within", "stage": "11", "parameter": "thresholds",
         "primary": 0.8, "values": [{"value": 0.8}, {"value": 0.9}, {"value": 0.95, "selected": False}]},
    ]})
    assert _n(axis_values=grid["selected"]) == 144


@pytest.mark.parametrize("values, message", [
    ({"codings": ["a"]}, "unknown axes codings; known: definitions"),
    ({"weightings": ["each document equal", "none"]}, "unknown value 'none'; known: each document equal"),
    ({"rounds": ["pooled", "summer"]}, "unknown value 'summer'; known: .*pilot"),
    ({"thresholds": [0.8, 1.2]}, "not a number from 0 to 1"),
    ({"thresholds": [0.8, True]}, "not a number from 0 to 1"),
    ({"thresholds": [0.8, 0.8]}, "listed more than once"),
    ({"thresholds": [0.9]}, "must include 0.8"),
    ({"thresholds": 0.8}, "must be a list"),
    ({"rounds": "pooled"}, "must be a list"),
])
def test_unknown_axes_and_values_are_errors(values, message):
    with pytest.raises(ValueError, match=message):
        _n(axis_values=values)
