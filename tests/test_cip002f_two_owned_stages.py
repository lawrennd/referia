"""CIP-002F: a variant that owns two stages, each with a ``parameters`` store."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.variants import (
    Variant,
    build_variant_folder,
    load_study_stages,
    variant_freshness,
)

from test_cip002d_pipeline_run import _button, _write_stage
from test_cip002f_runner_write_guard import _column, _primary, _primary_hashes

Z = Variant("z", {"02_more": {"suffix": "z"}})


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    """``_primary`` plus ``03_next`` (b.csv + parameters -> c.csv), all run."""
    root = _primary(tmp_path_factory.mktemp("template") / "study")
    params = root / "_data" / "03_next"
    params.mkdir(parents=True)
    # Written by hand: Save reformats this file, so its bytes change on a run.
    (params / "parameters.yml").write_text("# tail\n- {index: p, tail: t}\n", encoding="utf-8")
    button = _button("_next", "next", "{{ x }}{{ t }}", "more")
    button["args"]["compute"]["row_args"]["t"] = "tail"
    _write_stage(root, "03_next", {
        "input": {"type": "csv", "filename": "b.csv", "index": "id"},
        "parameters": {
            "type": "yaml", "directory": "_data/03_next", "filename": "parameters.yml",
            "index": "index", "select": "p",
        },
        "output": {"type": "csv", "filename": "c.csv", "index": "id", "columns": ["next"]},
        "review": [{"type": "Textarea", "field": "next"}, button],
        "execute": ["_next"],
    })
    result = execute_run(plan_run(root, only="03_next"), snapshot=False)
    assert result.state == "completed", result.error
    return root


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _build(study: Path, mode: str = "link") -> Path:
    return build_variant_folder(study, Z, load_study_stages(study), mode=mode)


def _run(folder: Path, **kw):
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error
    return result


@pytest.mark.parametrize("mode", ["link", "copy"])
def test_both_owned_stages_save_and_the_primary_is_untouched(study, mode):
    before = _primary_hashes(study)
    folder = _build(study, mode)
    result = _run(folder)
    assert [(s.id, s.current) for s in result.stages] == [("02_more", True), ("03_next", True)]
    assert _column(folder / "c.csv") == ["a-c-zt", "b-c-zt"]
    assert _primary_hashes(study) == before


def test_only_owned_stages_get_their_own_parameters_file(study):
    folder = _build(study)
    for stage in ("02_more", "03_next"):
        path = folder / "_data" / stage / "parameters.yml"
        assert path.is_file() and not path.is_symlink(), stage


def test_primary_parameter_change_reaches_an_unchanged_owned_stage(study):
    folder = _build(study)
    _run(folder)
    path = study / "_data/03_next/parameters.yml"
    path.write_text(yaml.safe_dump([{"index": "p", "tail": "u"}]), encoding="utf-8")
    fresh = variant_freshness(folder)
    assert fresh["status"] == "out_of_date"
    assert fresh["rerun_from"] == "03_next"
    _build(study)
    _run(folder, refresh=True)
    assert variant_freshness(folder)["status"] == "current"
    assert _column(folder / "c.csv") == ["a-c-zu", "b-c-zu"]


def test_refreshing_without_a_rebuild_stays_current_after_save_reformats(study):
    folder = _build(study)
    _run(folder)
    _run(folder, refresh=True)
    assert variant_freshness(folder)["status"] == "current"


def test_editing_the_variants_own_copy_marks_it_out_of_date(study):
    folder = _build(study)
    (folder / "_data/03_next/parameters.yml").write_text(
        yaml.safe_dump([{"index": "p", "tail": "edited"}]), encoding="utf-8"
    )
    _run(folder)
    assert variant_freshness(folder)["changed"] == ["_data/03_next/parameters.yml"]


def test_a_rerun_with_nothing_to_compute_stays_current(study):
    folder = _build(study)
    _run(folder)
    result = _run(folder)
    assert [(s.n_ok, s.current) for s in result.stages] == [(0, True), (0, True)]
    assert variant_freshness(folder)["status"] == "current"


def test_recomputing_one_stage_marks_the_next_as_needing_a_rerun(study):
    folder = _build(study)
    _run(folder)
    _run(folder, only="02_more", refresh=True)
    fresh = variant_freshness(folder)
    assert fresh["status"] == "out_of_date"
    assert fresh["stale_stages"] == ["03_next"]
