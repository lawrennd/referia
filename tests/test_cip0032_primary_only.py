"""Tests for CIP-0032: the ``variants: primary_only`` stage marker."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import PipelineRunError, execute_run, plan_run
from referia.assess.variants import (
    Variant,
    VariantError,
    build_variant_folder,
    check_variants,
    is_primary_only,
    load_study_stages,
    owned_stages,
    primary_only_stages,
    read_variant_manifest,
    variant_freshness,
)

from test_cip002d_pipeline_run import _button, _write_stage
from test_cip002f_runner_write_guard import _primary

Z = Variant("z", {"02_more": {"suffix": "z"}})


def _add_gather(root: Path, *, marker: str | None = "primary_only") -> None:
    """``03_gather`` reads ``b.csv`` and writes ``c.csv``; it runs in the primary study."""
    meta = {
        "input": {"type": "csv", "filename": "b.csv", "index": "id"},
        "output": {"type": "csv", "filename": "c.csv", "index": "id", "columns": ["gathered"]},
        "review": [
            {"type": "Textarea", "field": "gathered"},
            _button("_gather", "gathered", "{{ x }}-g", "more"),
        ],
        "execute": ["_gather"],
    }
    if marker is not None:
        meta["variants"] = marker
    _write_stage(root, "03_gather", meta)


def _set_marker(root: Path, marker: str | None) -> None:
    path = root / "03_gather.md"
    meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])
    if marker is None:
        meta.pop("variants", None)
    else:
        meta["variants"] = marker
    path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    root = _primary(tmp_path_factory.mktemp("template") / "study")
    _add_gather(root)
    result = execute_run(plan_run(root, only="03_gather"), snapshot=False)
    assert result.state == "completed", result.error
    return root


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _stages(root: Path):
    return load_study_stages(root)


# ---------------------------------------------------------------------------
# The marker
# ---------------------------------------------------------------------------


def test_is_primary_only_reads_the_frontmatter_value():
    assert is_primary_only({"variants": "primary_only"}) is True
    assert is_primary_only({}) is False
    assert is_primary_only(None) is False
    with pytest.raises(VariantError, match="not recognised"):
        is_primary_only({"variants": "primary-only"})


def test_primary_only_stages_names_the_marked_stage(study):
    assert primary_only_stages(_stages(study)) == {"03_gather"}


def test_bad_marker_value_names_the_stage(study):
    _set_marker(study, "sometimes")
    with pytest.raises(VariantError, match="03_gather"):
        primary_only_stages(_stages(study))


def test_gather_is_a_descendant_but_not_owned(study):
    stages = _stages(study)
    assert "03_gather" in stages.descendants("02_more")
    assert owned_stages(stages, Z) == ["02_more"]


def test_unmarked_gather_is_owned_as_before(study):
    _set_marker(study, None)
    assert owned_stages(_stages(study), Z) == ["02_more", "03_gather"]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_check_accepts_a_variant_upstream_of_a_sink_marker(study):
    check_variants(_stages(study), [Z])


def test_check_refuses_set_on_a_marked_stage(study):
    with pytest.raises(VariantError, match="primary-only and cannot be changed"):
        check_variants(_stages(study), [Variant("g", {"03_gather": {"x": 1}})])


def test_check_refuses_a_marked_stage_with_an_owned_descendant(study):
    _write_stage(study, "04_after", {
        "input": {"type": "csv", "filename": "c.csv", "index": "id"},
        "output": {"type": "csv", "filename": "d.csv", "index": "id", "columns": ["after"]},
        "review": [{"type": "Textarea", "field": "after"}],
    })
    with pytest.raises(VariantError, match=r"primary-only stage '03_gather' has descendants.*04_after"):
        check_variants(_stages(study), [Z])


# ---------------------------------------------------------------------------
# Variant folders and runs
# ---------------------------------------------------------------------------


def test_built_variant_does_not_own_the_marked_stage_and_links_its_store(study):
    folder = build_variant_folder(study, Z, _stages(study))
    manifest = read_variant_manifest(folder)
    assert manifest["owned_stages"] == ["02_more"]
    assert (folder / "03_gather.md").exists()
    assert (folder / "c.csv").is_symlink()


def test_default_variant_run_skips_the_marked_stage(study):
    folder = build_variant_folder(study, Z, _stages(study))
    before = (study / "c.csv").read_bytes()
    plan = plan_run(folder, count_rows=False)
    assert [s.id for s in plan.run_stages] == ["02_more"]
    result = execute_run(plan, snapshot=False)
    assert result.state == "completed", result.error
    assert (folder / "c.csv").is_symlink()
    assert (study / "c.csv").read_bytes() == before


@pytest.mark.parametrize("kwargs", [{"only": "03_gather"}, {"to": "03_gather"}, {"from_stage": "03_gather"}])
def test_naming_the_marked_stage_is_refused_with_its_own_message(study, kwargs):
    folder = build_variant_folder(study, Z, _stages(study))
    with pytest.raises(PipelineRunError, match=r"stage '03_gather' is primary-only; run it in the primary study"):
        plan_run(folder, count_rows=False, **kwargs)


def test_bad_marker_in_a_variant_folder_is_a_run_error(study):
    folder = build_variant_folder(study, Z, _stages(study))
    _set_marker(folder, "sometimes")
    with pytest.raises(PipelineRunError, match="not recognised"):
        plan_run(folder, count_rows=False)


def test_primary_run_still_runs_the_marked_stage(study):
    plan = plan_run(study, count_rows=False)
    assert "03_gather" in [s.id for s in plan.run_stages]


# ---------------------------------------------------------------------------
# Freshness
# ---------------------------------------------------------------------------


def test_stale_manifest_listing_a_now_marked_stage_is_out_of_date(study):
    _set_marker(study, None)
    folder = build_variant_folder(study, Z, _stages(study))
    assert read_variant_manifest(folder)["owned_stages"] == ["02_more", "03_gather"]
    result = execute_run(plan_run(folder, count_rows=False), snapshot=False)
    assert result.state == "completed", result.error
    assert variant_freshness(folder)["status"] == "current"
    _set_marker(study, "primary_only")
    fresh = variant_freshness(folder)
    assert fresh["status"] == "out_of_date"
    assert any("03_gather: now primary-only" in c for c in fresh["changed"])
    # Rebuilding drops the stage and the note.
    rebuilt = build_variant_folder(study, Z, _stages(study))
    assert read_variant_manifest(rebuilt)["owned_stages"] == ["02_more"]
    assert all("primary-only" not in c for c in variant_freshness(rebuilt)["changed"])
