"""Tests for CIP-002F step 1: reading and checking ``variants.yml``."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    Variant,
    VariantError,
    check_variants,
    first_changed_stage,
    load_study_stages,
    load_variants,
    owned_stages,
)


def _write_stage(root: Path, name: str, meta: dict) -> None:
    body = {"layout": "referia", "referia_config_version": 1, **meta}
    (root / f"{name}.md").write_text(
        "---\n" + yaml.safe_dump(body, sort_keys=False) + "---\n", encoding="utf-8"
    )


def _params(root: Path, stage: str, values) -> dict:
    folder = root / "_data" / stage
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "parameters.yml").write_text(yaml.safe_dump(values), encoding="utf-8")
    return {"type": "yaml", "directory": f"_data/{stage}", "filename": "parameters.yml"}


def _csv(name: str) -> dict:
    return {"type": "csv", "directory": "_data/corpus", "filename": name, "index": "id"}


CIP_VARIANTS = [
    {"name": "k60", "set": {"03_cluster": {"n_vq": 60}}},
    {"name": "k90", "set": {"03_cluster": {"n_vq": 90}}},
    {"name": "prompt_b", "set": {"02_extract": {"prompt_variant": "B_broader"}}},
    {"name": "prompt_c", "set": {"02_extract": {"prompt_variant": "C_no_decon"}}},
]


@pytest.fixture
def study(tmp_path: Path) -> Path:
    """01_turns -> 02_extract -> 03_cluster -> 04_grain, plus 10_multiverse."""
    root = tmp_path / "study"
    root.mkdir()
    _write_stage(root, "01_turns", {"output": _csv("turns.csv")})
    _write_stage(root, "02_extract", {
        "parameters": _params(root, "02_extract", {"prompt_variant": "A_default", "temperature": 0}),
        "input": _csv("turns.csv"),
        "output": _csv("phrases.csv"),
    })
    _write_stage(root, "03_cluster", {
        "parameters": _params(root, "03_cluster", {"n_vq": 75}),
        "input": _csv("phrases.csv"),
        "output": _csv("codebook.csv"),
    })
    _write_stage(root, "04_grain", {"input": _csv("codebook.csv"), "output": _csv("grain.csv")})
    _write_stage(root, "10_multiverse", {"input": _csv("grain.csv")})
    return root


def _write_variants(root: Path, data) -> None:
    path = root / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_cip_example_loads_and_finds_first_changed_stage(study):
    _write_variants(study, CIP_VARIANTS)
    stages = load_study_stages(study)
    variants = load_variants(study)
    check_variants(stages, variants)
    first = {v.name: first_changed_stage(stages, v) for v in variants}
    assert first == {
        "k60": "03_cluster",
        "k90": "03_cluster",
        "prompt_b": "02_extract",
        "prompt_c": "02_extract",
    }


def test_owned_stages_are_first_changed_stage_and_descendants(study):
    stages = load_study_stages(study)
    k60 = Variant("k60", {"03_cluster": {"n_vq": 60}})
    prompt_b = Variant("prompt_b", {"02_extract": {"prompt_variant": "B_broader"}})
    assert owned_stages(stages, k60) == ["03_cluster", "04_grain", "10_multiverse"]
    assert owned_stages(stages, prompt_b) == [
        "02_extract", "03_cluster", "04_grain", "10_multiverse",
    ]


def test_earliest_changed_stage_wins(study):
    stages = load_study_stages(study)
    both = Variant("both", {
        "03_cluster": {"n_vq": 60},
        "02_extract": {"prompt_variant": "B_broader"},
    })
    assert first_changed_stage(stages, both) == "02_extract"


def test_setting_current_value_changes_nothing(study):
    stages = load_study_stages(study)
    same = Variant("same", {"03_cluster": {"n_vq": 75}})
    check_variants(stages, [same])
    assert first_changed_stage(stages, same) is None
    assert owned_stages(stages, same) == []


def test_no_variants_file_means_no_variants(study):
    assert load_variants(study) == []


@pytest.mark.parametrize(
    "variants, message",
    [
        ([{"name": "x", "set": {"99_missing": {"a": 1}}}], "unknown stage '99_missing'"),
        ([{"name": "x", "set": {"03_cluster": {"n_clusters": 60}}}], "unknown parameters for 03_cluster: n_clusters"),
        ([{"name": "x", "set": {"04_grain": {"a": 1}}}], "declares no parameters store"),
        (CIP_VARIANTS[:1] * 2, "'k60' is declared more than once"),
        ([{"name": "../up", "set": {}}], "variant name '../up'"),
        ([{"name": ".hidden", "set": {}}], "variant name '.hidden'"),
    ],
)
def test_invalid_variants_name_the_entry(study, variants, message):
    _write_variants(study, variants)
    stages = load_study_stages(study)
    with pytest.raises(VariantError, match=message.replace("(", r"\(")):
        check_variants(stages, load_variants(study))


@pytest.mark.parametrize(
    "data, message",
    [
        ({"k60": {}}, "expected a list of variants"),
        ([{"set": {}}], "entry 1 needs a name"),
        ([{"name": "k60", "sets": {}}], "unknown keys"),
        ([{"name": "k60", "set": {"03_cluster": 60}}], "set must map each stage"),
    ],
)
def test_malformed_file_is_rejected(study, data, message):
    _write_variants(study, data)
    with pytest.raises(VariantError, match=message):
        load_variants(study)


def test_record_list_parameters_use_index_and_select(tmp_path):
    root = tmp_path / "study"
    root.mkdir()
    block = _params(root, "03_cluster", [
        {"index": "v1", "n_vq": 75},
        {"index": "v2", "n_vq": 40},
    ])
    _write_stage(root, "03_cluster", {
        "parameters": {**block, "index": "index", "select": "v2"},
        "output": _csv("codebook.csv"),
    })
    stages = load_study_stages(root)
    assert first_changed_stage(stages, Variant("k40", {"03_cluster": {"n_vq": 40}})) is None
    assert first_changed_stage(stages, Variant("k75", {"03_cluster": {"n_vq": 75}})) == "03_cluster"
