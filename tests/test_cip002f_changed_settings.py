"""CIP-002F: a variant whose settings change does not keep its old results as current."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    NEEDS_REFRESH_KEY,
    STAGE_INPUTS_KEY,
    prepare_variants,
    read_variant_manifest,
    variant_freshness,
    variant_status,
    variant_statuses,
)
from referia.cli import main as cli_main

from test_cip002f_runner_write_guard import _column
from test_cip002f_two_owned_stages import _template  # noqa: F401  (module fixture)


@pytest.fixture
def study(_template, tmp_path) -> Path:  # noqa: F811
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _declare(study: Path, settings: dict) -> None:
    path = study / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump([{"name": "z", "set": settings}]), encoding="utf-8")


def _run(study: Path, settings: dict, **kw):
    """Declare *settings*, rebuild the folder and run it, as ``referia run --variant`` does."""
    _declare(study, settings)
    (folder,) = prepare_variants(study)
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error
    return folder, result


BOTH = {"02_more": {"suffix": "z"}, "03_next": {"tail": "y"}}


def test_first_run_needs_no_refresh(study):
    folder, result = _run(study, BOTH)
    assert all(s.current for s in result.stages)
    assert variant_status(study, "z") == "current"
    assert NEEDS_REFRESH_KEY not in read_variant_manifest(folder)


def test_edited_declaration_is_out_of_date_before_any_rebuild(study):
    _run(study, BOTH)
    _declare(study, {"02_more": {"suffix": "z"}, "03_next": {"tail": "x"}})
    (entry,) = variant_statuses(study)
    assert entry["status"] == "out_of_date"
    assert entry["changed"] == ["03_next: settings changed since the folder was built"]
    assert entry["rerun_from"] == "03_next"
    assert variant_status(study, "z") == "out_of_date"


def test_run_without_refresh_does_not_make_old_results_current(study):
    _run(study, BOTH)
    changed = {"02_more": {"suffix": "w"}, "03_next": {"tail": "y"}}
    folder, result = _run(study, changed)
    # The filled rows were skipped, so these are still the results for "z".
    assert _column(folder / "b.csv") == ["a-c-z", "b-c-z"]
    assert not any(s.current for s in result.stages)
    fresh = variant_freshness(folder)
    assert fresh["status"] == "not_run"
    assert "02_more: has results from earlier settings; rerun with --refresh" in fresh["changed"]

    folder, result = _run(study, changed, refresh=True)
    assert _column(folder / "c.csv") == ["a-c-wy", "b-c-wy"]
    assert all(s.current for s in result.stages)
    assert variant_status(study, "z") == "current"


def test_stages_before_the_changed_setting_keep_their_records(study):
    _run(study, BOTH)
    _declare(study, {"02_more": {"suffix": "z"}, "03_next": {"tail": "x"}})
    (folder,) = prepare_variants(study)
    manifest = read_variant_manifest(folder)
    assert set(manifest[STAGE_INPUTS_KEY]) == {"02_more"}
    assert manifest[NEEDS_REFRESH_KEY] == ["03_next"]
    assert variant_freshness(folder)["rerun_from"] == "03_next"


def test_pending_refresh_survives_another_rebuild(study):
    _run(study, BOTH)
    _declare(study, {"02_more": {"suffix": "z"}, "03_next": {"tail": "x"}})
    prepare_variants(study)
    (folder,) = prepare_variants(study)
    assert read_variant_manifest(folder)[NEEDS_REFRESH_KEY] == ["03_next"]


def test_declaring_the_primary_value_is_not_a_change(study):
    _run(study, {"02_more": {"suffix": "z"}})
    _declare(study, {"02_more": {"suffix": "z", "note": "a"}})
    assert variant_status(study, "z") == "current"
    prepare_variants(study)
    assert variant_status(study, "z") == "current"


@pytest.mark.parametrize("mode", ["link", "copy"])
def test_a_newly_owned_stage_does_not_start_from_the_primary_output(study, mode):
    _declare(study, {"03_next": {"tail": "y"}})
    (folder,) = prepare_variants(study)
    if mode == "copy":
        manifest = {**read_variant_manifest(folder), "mode": "copy"}
        (folder / "variant.yml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
        prepare_variants(study)
    assert (folder / "b.csv").exists()  # shared with the primary
    before = (study / "b.csv").read_bytes()
    folder, result = _run(study, BOTH)
    assert _column(folder / "b.csv") == ["a-c-z", "b-c-z"]
    assert result.stages[0].current
    assert (study / "b.csv").read_bytes() == before


def test_marking_a_stage_primary_only_keeps_the_other_records(study):
    folder, _ = _run(study, {"02_more": {"suffix": "z"}})
    path = study / "03_next.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("---\n", "---\nvariants: primary_only\n", 1),
        encoding="utf-8",
    )
    prepare_variants(study)
    manifest = read_variant_manifest(folder)
    assert manifest["owned_stages"] == ["02_more"]
    assert set(manifest[STAGE_INPUTS_KEY]) == {"02_more"}
    assert variant_status(study, "z") == "current"


def test_dry_run_says_a_refresh_is_needed(study, capsys):
    _run(study, BOTH)
    _declare(study, {"02_more": {"suffix": "w"}, "03_next": {"tail": "y"}})
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(study), "--variant", "z", "--dry-run"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "Not run with these settings: 02_more: has results from earlier settings" in out
    assert "pass --refresh" in out
