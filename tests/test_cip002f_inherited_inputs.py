"""CIP-002F: freshness covers the stores a variant stage reads through ``inherit``."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.variants import (
    STAGE_INPUTS_KEY,
    Variant,
    VariantError,
    build_variant_folder,
    load_study_stages,
    read_variant_manifest,
    variant_freshness,
)

from test_cip002d_pipeline_run import _button, _write_stage
from test_cip002f_runner_write_guard import _primary

Z = Variant("z", {"02_more": {"suffix": "z"}})


def _inherit_input(root: Path, stage: str, parent: str) -> None:
    """Make *stage* take its input from *parent*'s output instead of declaring it."""
    path = root / f"{stage}.md"
    meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])
    meta.pop("input")
    meta["inherit"] = {
        "directory": ".", "filename": f"{parent}.md", "along": "output", "ignore": ["viewer"],
    }
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    """``01_copy`` -> ``02_more`` -> ``03_next``, the last two reading by ``inherit``."""
    root = _primary(tmp_path_factory.mktemp("template") / "study")
    _inherit_input(root, "02_more", "01_copy")
    _write_stage(root, "03_next", {
        "input": {},
        "output": {"type": "csv", "filename": "c.csv", "index": "id", "columns": ["next"]},
        "review": [
            {"type": "Textarea", "field": "next"},
            _button("_next", "next", "{{ x }}-n", "more"),
        ],
        "execute": ["_next"],
    })
    _inherit_input(root, "03_next", "02_more")
    result = execute_run(plan_run(root), snapshot=False)
    assert result.state == "completed", result.error
    return root


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _built_and_run(study: Path, mode: str = "link") -> Path:
    folder = build_variant_folder(study, Z, load_study_stages(study), mode=mode)
    result = execute_run(plan_run(folder, count_rows=False), snapshot=False)
    assert result.state == "completed", result.error
    assert variant_freshness(folder)["status"] == "current"
    return folder


def _inputs(folder: Path, stage: str) -> set[str]:
    return set(read_variant_manifest(folder)[STAGE_INPUTS_KEY][stage]["inputs"])


@pytest.mark.parametrize("mode", ["link", "copy"])
def test_changing_an_inherited_store_marks_the_variant_out_of_date(study, mode):
    folder = _built_and_run(study, mode)
    path = study / "a.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("a-c", "changed"), encoding="utf-8")
    fresh = variant_freshness(folder)
    assert fresh["status"] == "out_of_date"
    assert fresh["changed"] == ["a.csv"]
    assert fresh["rerun_from"] == "02_more"


def test_only_shared_files_are_recorded(study):
    folder = _built_and_run(study)
    assert _inputs(folder, "02_more") == {"02_more.md", "a.csv", "_data/02_more/parameters.yml"}
    # b.csv and 02_more's parameters belong to the variant, not to the primary.
    assert _inputs(folder, "03_next") == {"03_next.md"}


def _forget(folder: Path, key: str) -> None:
    """Drop *key* from every record, as in a folder run before inherited stores were tracked."""
    path = folder / "variant.yml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    for record in manifest[STAGE_INPUTS_KEY].values():
        record["inputs"].pop(key, None)
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


def _set_modified(path: Path, seconds: int) -> None:
    now = path.stat().st_mtime + seconds
    os.utime(path, (now, now))


def test_an_old_record_is_current_when_the_store_predates_its_run(study):
    folder = _built_and_run(study)
    _set_modified(study / "a.csv", -3600)
    _forget(folder, "a.csv")
    assert variant_freshness(folder)["status"] == "current"
    # The next run fills the gap, without a refresh.
    result = execute_run(plan_run(folder, count_rows=False), snapshot=False)
    assert result.stages[0].id == "02_more" and result.stages[0].current
    assert "a.csv" in _inputs(folder, "02_more")


def test_an_old_record_is_out_of_date_when_the_store_changed_after_its_run(study):
    folder = _built_and_run(study)
    _set_modified(study / "a.csv", 3600)
    _forget(folder, "a.csv")
    assert variant_freshness(folder)["changed"] == ["a.csv"]


def test_an_old_record_without_a_run_summary_is_out_of_date(study):
    folder = _built_and_run(study)
    _forget(folder, "a.csv")
    shutil.rmtree(folder / "_runs")
    assert variant_freshness(folder)["changed"] == ["a.csv"]


def test_an_unreadable_config_names_the_stage(study):
    folder = _built_and_run(study)
    path = study / "02_more.md"
    path.write_text(path.read_text(encoding="utf-8").replace("01_copy.md", "missing.md"),
                    encoding="utf-8")
    with pytest.raises(VariantError, match="02_more: cannot read the stage config"):
        variant_freshness(folder)
