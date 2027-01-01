"""CIP-0023 Phase 3, step 7: choices.yml, its grid, and finding nested stores."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from referia import cli
from referia.assess.choices import (
    ChoicesError,
    check_choices,
    compare_choices,
    load_choices,
    multiverse_grid,
    parse_choices,
)
from referia.assess.compute.pipeline import _path_matches, discover_pipeline_edges
from referia.assess.variants import (
    build_variant_folder,
    load_study_stages,
    load_variants,
    owned_stages,
)

CHOICES = """
gather: {stage: 05_gather, complete: complete}
choices:
  - id: prompt
    title: Extraction prompt
    kind: branch
    stage: 01_extract
    parameter: prompt
    values: [{value: A}, {value: B, name: prompt_b}, {value: C, name: prompt_c}]
  - id: clusters
    kind: branch
    stage: 02_cluster
    parameter: k
    values:
      - {value: 60, name: k60}
      - {value: 75}
      - {value: 90, name: k90}
      - {value: 105, name: k105}
      - {value: 120, name: k120, selected: false, note: "failed the size rule"}
  - {id: run, kind: within, stage: 03_lens, parameter: n_runs, count: 5}
  - id: rule
    kind: within
    stage: 03_lens
    parameter: rules
    primary: plain
    values: [{value: plain}, {value: harder}, {value: softer}, {value: hard}]
  - id: baseline
    kind: within
    stage: 04_arms
    parameter: baselines
    primary: weighted
    values: [{value: weighted}, {value: pooled}]
  - id: threshold
    kind: within
    stage: 04_arms
    parameter: thresholds
    primary: 0.5
    values: [{value: 0.4}, {value: 0.5}, {value: 0.6}]
  - id: comparison
    kind: within
    stage: 04_arms
    fixed: analysis/comparison.py
    primary: all
    values: [{value: all}, {value: some}, {value: one}]
products:
  fingerprint: {choices: [prompt, clusters, run, rule, baseline, comparison], results_each: 2}
  cross: {choices: [prompt, clusters, threshold], results_each: 2}
repeats:
  - product: fingerprint
    where: {comparison: one, baseline: pooled}
    same_as: {baseline: weighted}
    reason: the same calculation
"""

NAMES = [
    "primary", "k60", "k90", "k105",
    "prompt_b", "prompt_b_k60", "prompt_b_k90", "prompt_b_k105",
    "prompt_c", "prompt_c_k60", "prompt_c_k90", "prompt_c_k105",
]


@pytest.fixture
def data():
    return yaml.safe_load(CHOICES)


def _choice(data, cid):
    return next(c for c in data["choices"] if c["id"] == cid)


def _untick(data, cid, value):
    next(v for v in _choice(data, cid)["values"] if v["value"] == value)["selected"] = False


def _stage(root, sid, *, reads=(), columns=None, extra=None, parameters=None):
    meta = {
        "layout": "referia",
        "title": sid,
        "output": {"type": "yaml", "directory": "_data", "filename": f"{sid}.yml"},
        **(extra or {}),
    }
    if columns:
        meta["output"]["columns"] = columns
    if reads:
        meta["input"] = [{"type": "yaml", "directory": "_data", "filename": f"{r}.yml"} for r in reads]
    if parameters is not None:
        meta["parameters"] = {"type": "yaml", "directory": f"_data/{sid}", "filename": "parameters.yml"}
        (root / "_data" / sid).mkdir(parents=True, exist_ok=True)
        (root / "_data" / sid / "parameters.yml").write_text(yaml.safe_dump(parameters))
    (root / f"{sid}.md").write_text(f"---\n{yaml.safe_dump(meta)}---\n")


GATHER_INPUT = {
    "type": "hstack",
    "specifications": [
        {"type": "yaml_directory", "source": [
            {"directory": "_data", "glob": "04_arms.yml"},
            {"directory": "_variants", "glob": "*/_data/04_arms.yml"},
        ]},
        {"type": "yaml", "directory": "_data", "filename": "03_lens.yml"},
    ],
}


@pytest.fixture
def study(tmp_path, data):
    _stage(tmp_path, "01_extract", parameters={"prompt": "A"})
    _stage(tmp_path, "02_cluster", reads=["01_extract"], parameters={"k": 75})
    _stage(tmp_path, "03_lens", reads=["02_cluster"],
           parameters={"n_runs": 5, "rules": "plain,harder,softer,hard"})
    _stage(tmp_path, "04_arms", reads=["03_lens"],
           parameters={"baselines": ["weighted", "pooled"], "thresholds": "0.4,0.5,0.6"})
    _stage(tmp_path, "05_gather", columns=["complete"],
           extra={"variants": "primary_only", "input": GATHER_INPUT})
    (tmp_path / "analysis").mkdir()
    (tmp_path / "analysis" / "comparison.py").write_text("")
    folder = tmp_path / "_data" / "10_multiverse"
    folder.mkdir(parents=True)
    (folder / "choices.yml").write_text(CHOICES)
    _declare(tmp_path, [
        {"name": b["name"], "set": b["set"]} for b in multiverse_grid(data)["branches"][1:]
    ])
    return tmp_path


def _declare(root, variants):
    (root / "_data/10_multiverse/variants.yml").write_text(yaml.safe_dump(variants, sort_keys=False))


def _write(root, data):
    (root / "_data/10_multiverse/choices.yml").write_text(yaml.safe_dump(data, sort_keys=False))


# --- the grid ---------------------------------------------------------------


def test_grid_names_settings_and_order(data):
    grid = multiverse_grid(data)
    assert [b["name"] for b in grid["branches"]] == NAMES
    by_name = {b["name"]: b for b in grid["branches"]}
    assert by_name["primary"]["set"] == {}
    assert by_name["primary"]["values"] == {"prompt": "A", "clusters": 75}
    assert by_name["prompt_b_k60"]["set"] == {"01_extract": {"prompt": "B"}, "02_cluster": {"k": 60}}
    assert grid["selected"]["clusters"] == [60, 75, 90, 105]
    assert grid["selected"]["run"] == 5


def test_product_sizes_leave_out_repeats(data):
    products = multiverse_grid(data)["products"]
    assert products["fingerprint"] == {
        "choices": ["prompt", "clusters", "run", "rule", "baseline", "comparison"],
        "combinations": 1200,
        "results": 2400,
        "per_branch": {"combinations": 100, "results": 200},
        "repeats": 240,
        "left_out": 0,
    }
    assert (products["cross"]["combinations"], products["cross"]["results"]) == (36, 72)
    assert products["cross"]["per_branch"] == {"combinations": 3, "results": 6}


def test_a_repeat_counts_when_the_value_it_repeats_is_not_selected(data):
    _untick(data, "baseline", "pooled")
    assert multiverse_grid(data)["products"]["fingerprint"]["combinations"] == 720
    data = yaml.safe_load(CHOICES)
    _choice(data, "baseline")["primary"] = "pooled"
    _untick(data, "baseline", "weighted")
    size = multiverse_grid(data)["products"]["fingerprint"]
    assert (size["combinations"], size["repeats"]) == (720, 0)


def test_without_products_everything_is_multiplied(data):
    del data["products"], data["repeats"]
    assert multiverse_grid(data)["products"]["all"]["combinations"] == 4320


def test_an_excluded_branch_is_not_declared(data):
    data["exclude"] = [{"where": {"prompt": "C", "clusters": 105}, "reason": "too sparse"}]
    grid = multiverse_grid(data)
    assert [b["name"] for b in grid["branches"]] == NAMES[:-1]
    assert grid["products"]["fingerprint"]["combinations"] == 1100
    assert grid["products"]["fingerprint"]["left_out"] == 0
    assert grid["excluded"] == [
        {"product": None, "where": {"prompt": "C", "clusters": 105}, "reason": "too sparse"}
    ]


def test_an_exclusion_inside_a_branch_is_still_calculated_by_the_stage(data):
    data["exclude"] = [
        {"product": "cross", "where": {"prompt": "C", "threshold": 0.4}, "reason": "too few"}
    ]
    grid = multiverse_grid(data)
    assert len(grid["branches"]) == 12
    assert grid["products"]["cross"]["combinations"] == 32
    assert grid["products"]["cross"]["left_out"] == 4
    assert grid["products"]["cross"]["per_branch"]["combinations"] == 3
    assert grid["products"]["fingerprint"]["combinations"] == 1200


def test_an_exclusion_without_a_product_applies_wherever_its_choices_are(data):
    data["exclude"] = [{"where": {"threshold": 0.4}, "reason": "too few"}]
    products = multiverse_grid(data)["products"]
    assert products["cross"]["combinations"] == 24
    assert products["fingerprint"]["left_out"] == 0


def test_a_product_may_leave_out_a_branch_choice(data):
    data["products"]["lengths"] = {"choices": ["prompt"]}
    assert multiverse_grid(data)["products"]["lengths"]["combinations"] == 3


def test_repeats_can_follow_one_another_but_not_in_a_circle(data):
    data["repeats"] = [
        {"product": "fingerprint", "where": {"rule": "hard"}, "same_as": {"rule": "softer"}, "reason": "r"},
        {"product": "fingerprint", "where": {"rule": "softer"}, "same_as": {"rule": "harder"}, "reason": "r"},
    ]
    assert multiverse_grid(data)["products"]["fingerprint"]["per_branch"]["combinations"] == 60
    data["repeats"].append(
        {"product": "fingerprint", "where": {"rule": "harder"}, "same_as": {"rule": "hard"}, "reason": "r"}
    )
    with pytest.raises(ChoicesError, match="circle"):
        multiverse_grid(data)


def test_grid_does_not_change_its_argument(data):
    before = copy.deepcopy(data)
    multiverse_grid(data)
    assert data == before


def test_branch_names_that_join_to_the_same_name_are_refused(data):
    _choice(data, "prompt")["values"].append({"value": "D", "name": "k60"})
    with pytest.raises(ChoicesError, match="'k60' is declared more than once"):
        multiverse_grid(data)


# --- mistakes in the file ---------------------------------------------------


def _set(cid, **changes):
    def change(data):
        choice = _choice(data, cid)
        for key, value in changes.items():
            choice.pop(key, None) if value is None else choice.__setitem__(key, value)
    return change


def _top(key, value):
    return lambda data: data.__setitem__(key, value)


def _repeat(**changes):
    return lambda data: data["repeats"][0].update(changes)


def _exclude(**rule):
    return _top("exclude", [{"reason": "r", **rule}])


@pytest.mark.parametrize("change, message", [
    (_top("extra", 1), "unknown keys extra"),
    (_top("choices", None), "needs 'choices'"),
    (_top("choices", []), "at least one choice"),
    (_top("choices", {"a": 1}), "choices must be a list"),
    (_top("choices", ["a"]), "choice 1 must be a mapping"),
    (_set("prompt", id=3), "id must be text"),
    (_set("prompt", kind="both"), "must be 'branch' or 'within'"),
    (_set("prompt", id="clusters"), "choice 'clusters' is declared more than once"),
    (_set("rule", parameter="n_runs"), "'03_lens: n_runs' is declared more than once"),
    (_set("prompt", parameter=None), "either 'parameter', or 'fixed'"),
    (_set("prompt", fixed="a.py"), "either 'parameter', or 'fixed'"),
    (_set("prompt", fixed="a.py", parameter=None), "cannot be fixed"),
    (_set("prompt", count=3), "either 'values' or 'count'"),
    (_set("prompt", count=3, values=None), "needs 'values', not 'count'"),
    (_set("run", count=0), "whole number of 1 or more"),
    (_set("run", count=True), "whole number of 1 or more"),
    (_set("run", primary=1), "does not apply to a count"),
    (_set("prompt", primary="A"), "the one without a 'name'"),
    (_set("prompt", values=[]), "at least one value"),
    (_set("prompt", values=[{"value": None}]), "needs 'value'"),
    (_set("prompt", values=[{"value": "A"}, {"value": "B"}]), "found 2"),
    (_set("prompt", values=[{"value": "A"}, {"value": "A", "name": "b"}]), "more than once"),
    (_set("prompt", values=[{"value": "A"}, {"value": "B", "name": "b"}, {"value": "C", "name": "b"}]),
     "name 'b' is used more than once"),
    (_set("prompt", values=[{"value": "A"}, {"value": "B", "name": "../b"}]), "must be letters"),
    (_set("prompt", values=[{"value": "A"}, {"value": "B", "name": "primary"}]), "not be 'primary'"),
    (_set("prompt", values=[{"value": "A", "selected": False}]), "must be selected"),
    (_set("prompt", values=[{"value": "A", "selected": "yes"}]), "true or false"),
    (_set("prompt", allowed=["A", "B"]), "'C' is not one of the allowed"),
    (_set("rule", primary=None), "needs 'primary'"),
    (_set("rule", primary="other"), "not one of its values"),
    (_set("rule", values=[{"value": "plain", "name": "p"}]), "only values of a branch"),
    (_set("rule", values=[{"value": ["plain"]}]), "must be a single value"),
    (lambda d: _untick(d, "comparison", "one"), "comparison.py sets the values"),
    (_top("products", []), "must map each name"),
    (_top("products", {"p": {"choices": ["other"]}}), "unknown choices other"),
    (_top("products", {"p": {"choices": []}}), "at least one choice"),
    (_top("products", {"p": {"choices": ["run", "run"]}}), "more than once"),
    (_repeat(product="other"), "unknown product 'other'"),
    (_repeat(where={}), "must map choices to values"),
    (_repeat(where={"other": 1}), "unknown choice 'other'"),
    (_repeat(where={"threshold": 0.4}), "not in that product"),
    (_repeat(where={"run": 1}), "is a count"),
    (_repeat(where={"baseline": "other"}), "'other' is not a value of 'baseline'"),
    (_repeat(where={"prompt": "B"}, same_as={"prompt": "A"}), "only 'within' choices"),
    (_repeat(same_as={"baseline": "pooled"}), "must give another value"),
    (_repeat(same_as={"rule": "hard"}), "must give another value"),
    (_repeat(where={"baseline": "weighted"}, same_as={"baseline": "pooled"}), "swap where and same_as"),
    (_repeat(reason=None), "needs 'reason'"),
    (_exclude(where={"prompt": "A"}), "cannot be left out"),
    (_exclude(where={"threshold": 0.4, "rule": "hard"}), "no product has all of"),
    (_top("gather", {"stage": "05_gather"}), "needs 'complete'"),
])
def test_mistakes_are_refused_with_the_reason(data, change, message):
    change(data)
    with pytest.raises(ChoicesError, match=message):
        parse_choices(data)


# --- against a study --------------------------------------------------------


def test_a_matching_study_has_no_differences(study):
    found = compare_choices(study)
    assert found["agrees"] and found["differences"] == []
    assert found["products"]["fingerprint"]["combinations"] == 1200


def _differences(study):
    found = compare_choices(study)
    assert found["agrees"] is not bool(found["differences"])
    return {(d["kind"], d.get("branch") or d.get("choice")) for d in found["differences"]}


def test_differences_in_the_variants_file(study):
    path = study / "_data/10_multiverse/variants.yml"
    variants = [v for v in yaml.safe_load(path.read_text()) if v["name"] != "k60"]
    for v in variants:
        if v["name"] == "k90":
            v["set"] = {"02_cluster": {"k": 91}}
        if v["name"] == "prompt_c":
            v["name"] = "plain_c"
    variants.append({"name": "k200", "set": {"02_cluster": {"k": 200}}})
    _declare(study, variants)
    assert _differences(study) == {
        ("branch_not_declared", "k60"), ("branch_settings", "k90"),
        ("branch_name", "prompt_c"), ("branch_not_chosen", "k200"),
    }


def test_naming_a_primary_value_in_variants_is_not_a_difference(study):
    path = study / "_data/10_multiverse/variants.yml"
    variants = yaml.safe_load(path.read_text())
    variants[0]["set"]["01_extract"] = {"prompt": "A"}
    _declare(study, variants)
    assert compare_choices(study)["agrees"]


def test_differences_in_a_stage_list(study):
    _stage(study, "03_lens", reads=["02_cluster"], parameters={"n_runs": 4, "rules": "plain,harder"})
    _stage(study, "04_arms", reads=["03_lens"],
           parameters={"baselines": ["weighted", "pooled"], "thresholds": "0.6, 0.5, high"})
    assert _differences(study) == {("values", "run"), ("values", "rule"), ("values", "threshold")}


def test_yes_or_no_values_are_matched_in_text(study, data):
    data["choices"].append({
        "id": "robust", "kind": "within", "stage": "04_arms", "parameter": "robust",
        "primary": True, "values": [{"value": True}, {"value": False}],
    })
    _write(study, data)
    _stage(study, "04_arms", reads=["03_lens"], parameters={
        "baselines": ["weighted", "pooled"], "thresholds": "0.4,0.5,0.6", "robust": "true,false"})
    assert compare_choices(study)["agrees"]


@pytest.mark.parametrize("change, message", [
    (_set("prompt", stage="09_none"), "unknown stage '09_none'"),
    (_set("prompt", stage="05_gather"), "branches do not run stage"),
    (_set("prompt", parameter="none"), "has no parameter 'none'"),
    (_set("comparison", fixed="analysis/none.py"), "does not exist"),
    (_set("clusters", values=[{"value": 75}, {"value": 60.5, "name": "k"}]), "not a whole number"),
    (_set("clusters", values=[{"value": 75}, {"value": "60", "name": "k"}]), "not the same kind"),
    (_set("clusters", values=[{"value": 70}, {"value": 75, "name": "k75"}]), "primary run uses 75"),
    (_set("run", parameter="rules2"), "has no parameter"),
    (_set("rule", count=3, values=None, primary=None), "not a count"),
    (_set("baseline", values=[{"value": "weighted"}, {"value": 3}]), "not the same kind"),
    (_top("gather", {"stage": "09_none", "complete": "x"}), "gather: unknown stage"),
    (_top("gather", {"stage": "05_gather", "complete": "x"}), "does not save a field 'x'"),
])
def test_choices_that_do_not_fit_the_study(study, data, change, message):
    data["repeats"] = []
    change(data)
    with pytest.raises(ChoicesError, match=message):
        check_choices(load_study_stages(study), parse_choices(data))


def test_a_list_choice_needs_a_list(study, data):
    _stage(study, "04_arms", reads=["03_lens"], parameters={"baselines": 3, "thresholds": "0.5"})
    with pytest.raises(ChoicesError, match="not a list or comma-separated text"):
        check_choices(load_study_stages(study), parse_choices(data))


def test_a_missing_file_and_bad_yaml(study):
    path = study / "_data/10_multiverse/choices.yml"
    path.write_text("choices: [")
    with pytest.raises(ChoicesError, match="choices.yml"):
        load_choices(study)
    path.unlink()
    assert load_choices(study) is None
    with pytest.raises(ChoicesError, match="does not exist"):
        compare_choices(study)


# --- the command ------------------------------------------------------------


def _files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_command_reports_a_match_and_writes_nothing(study, capsys):
    before = _files(study)
    cli.main(["choices", "--root", str(study)])
    out = capsys.readouterr().out
    assert "12 branches: primary, k60" in out
    assert "fingerprint: 1,200 combinations, 2,400 results (240 repeats not counted)" in out
    assert "match these choices" in out
    assert _files(study) == before


def test_command_lists_differences_and_exclusions(study, data, capsys):
    data["exclude"] = [
        {"where": {"prompt": "C", "clusters": 105}, "reason": "too sparse"},
        {"product": "cross", "where": {"threshold": 0.4}, "reason": "too few"},
    ]
    _write(study, data)
    with pytest.raises(SystemExit) as stop:
        cli.main(["choices", "--root", str(study)])
    assert stop.value.code == 1
    out = capsys.readouterr().out
    assert "left out: prompt = C, clusters = 105 (too sparse)" in out
    assert "left out from cross: threshold = 0.4 (too few)" in out
    assert "11 left out" in out
    assert "differs: prompt_c_k105 is in _data/10_multiverse/variants.yml but is not chosen" in out


def test_command_as_json_and_with_a_mistake(study, capsys):
    cli.main(["choices", "--root", str(study), "--format", "json"])
    assert json.loads(capsys.readouterr().out)["agrees"] is True
    (study / "_data/10_multiverse/choices.yml").unlink()
    with pytest.raises(SystemExit) as stop:
        cli.main(["choices", "--root", str(study)])
    assert stop.value.code == 2
    assert "does not exist" in capsys.readouterr().err


# --- stores under specifications and source ---------------------------------


def test_a_gather_is_joined_to_its_inputs(study):
    stages = load_study_stages(study)
    into = {(e["from"], e["via"]) for e in stages.edges if e["to"] == "05_gather"}
    assert into == {("04_arms", "_data/04_arms.yml"), ("03_lens", "_data/03_lens.yml")}


def test_nested_stores_do_not_change_what_variants_own(study):
    stages = load_study_stages(study)
    owned = {v.name: owned_stages(stages, v) for v in load_variants(study)}
    assert owned["k60"] == ["02_cluster", "03_lens", "04_arms"]


def test_a_variant_folder_links_a_nested_file(study):
    _stage(study, "04_arms", parameters={"baselines": ["weighted"], "thresholds": "0.5"}, extra={
        "input": {"type": "hstack", "specifications": [
            {"type": "yaml", "directory": "_data", "filename": "03_lens.yml"},
            {"type": "yaml", "directory": "_data", "filename": "labels.yml"},
        ]},
    })
    (study / "_data/labels.yml").write_text("a: 1\n")
    (study / ".gitignore").write_text("_variants/\n")
    variant = next(v for v in load_variants(study) if v.name == "k60")
    folder = build_variant_folder(study, variant, load_study_stages(study))
    assert (folder / "_data/labels.yml").resolve() == (study / "_data/labels.yml").resolve()


def _metas(**reads):
    return [
        {"id": sid, "meta": {
            "output": {"directory": "_data", "filename": f"{sid}.yml"}, **({"input": read} if read else {}),
        }}
        for sid, read in reads.items()
    ]


def test_a_pattern_that_matches_later_results_does_not_make_a_loop():
    everything = {"source": {"directory": "_data", "glob": "*.yml"}}
    found = discover_pipeline_edges(stages=_metas(
        a=everything, b={"directory": "_data", "filename": "a.yml"}, c=everything,
    ))
    assert found["stages"] == ["a", "b", "c"]
    assert {(e["from"], e["to"]) for e in found["edges"]} == {("a", "b"), ("a", "c"), ("b", "c")}


def test_a_nested_file_named_in_a_circle_is_still_an_error():
    with pytest.raises(ValueError):
        discover_pipeline_edges(stages=_metas(
            a={"specifications": [{"directory": "_data", "filename": "b.yml"}]},
            b={"directory": "_data", "filename": "a.yml"},
        ))


@pytest.mark.parametrize("path, pattern, expected", [
    ("_data/a.yml", "_data/*.yml", True),
    ("./_data/a.yml", "_data//a.yml", True),
    ("_data/x/a.yml", "_data/*.yml", False),
    ("_data/x/y/a.yml", "_data/**/a.yml", True),
    ("_data/a.yml", "_data/**/a.yml", True),
    ("_data/a.yml", "_data", False),
    ("_data", "_data/a.yml", False),
])
def test_patterns_stay_within_a_folder(path, pattern, expected):
    assert _path_matches(path, pattern) is expected
