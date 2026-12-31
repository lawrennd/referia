"""Tests for CIP-002F step 3: the runner protects shared stores in a variant run."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import PipelineRunError, execute_run, open_stage_reviewer, plan_run
from referia.assess.snapshots import list_snapshots, read_snapshot
from referia.assess.variants import Variant, build_variant_folder, load_study_stages

from test_cip002d_pipeline_run import _make_study


def _primary(root: Path) -> Path:
    """``01_copy`` (items.json -> a.csv) then ``02_more`` (a.csv + parameters -> b.csv)."""
    _make_study(root)
    params = root / "_data" / "02_more"
    params.mkdir(parents=True)
    (params / "parameters.yml").write_text(
        yaml.safe_dump([{"index": "p", "suffix": "m", "note": "a"}]), encoding="utf-8"
    )
    md = root / "02_more.md"
    meta = yaml.safe_load(md.read_text(encoding="utf-8").split("---")[1])
    meta["parameters"] = {
        "type": "yaml", "directory": "_data/02_more", "filename": "parameters.yml",
        "index": "index", "select": "p",
    }
    compute = meta["review"][1]["args"]["compute"]
    compute["args"]["template"] = "{{ x }}-{{ s }}"
    compute["row_args"]["s"] = "suffix"
    md.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")
    (root / ".gitignore").write_text("_variants/\n_snapshots/\n", encoding="utf-8")
    result = execute_run(plan_run(root), snapshot=False)
    assert result.state == "completed", result.error
    return root


@pytest.fixture(scope="module")
def _primary_template(tmp_path_factory) -> Path:
    return _primary(tmp_path_factory.mktemp("template") / "study")


@pytest.fixture
def study(_primary_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_primary_template, root)
    return root


def _variant(study: Path, name: str, values: dict) -> Path:
    return build_variant_folder(study, Variant(name, {"02_more": values}), load_study_stages(study))


def _primary_hashes(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file() and "_variants" not in p.relative_to(root).parts
    }


def _column(path: Path) -> list[str]:
    return [line.split(",")[1] for line in path.read_text(encoding="utf-8").splitlines()[1:]]


def test_variant_run_starts_at_first_changed_stage(study):
    folder = _variant(study, "z", {"suffix": "z"})
    plan = plan_run(folder, count_rows=False)
    assert plan.variant["name"] == "z"
    assert [s.id for s in plan.run_stages] == ["02_more"]


def test_variant_run_from_shared_stage_is_refused(study):
    folder = _variant(study, "z", {"suffix": "z"})
    with pytest.raises(PipelineRunError, match="shares the stores of 01_copy"):
        plan_run(folder, from_stage="01_copy", count_rows=False)
    with pytest.raises(PipelineRunError, match="shares the stores of 01_copy"):
        plan_run(folder, only="01_copy", count_rows=False)

    # A plan altered by hand is refused by the runner too, before any run starts.
    plan = plan_run(folder, count_rows=False)
    plan.stages[0].run = True
    with pytest.raises(PipelineRunError, match="shares the stores of 01_copy"):
        execute_run(plan, snapshot=False)
    assert not (folder / "_runs").exists() or not any((folder / "_runs").glob("run-*"))


def test_output_linked_to_primary_store_is_refused_before_writing(study):
    folder = _variant(study, "z", {"suffix": "z"})
    (folder / "b.csv").symlink_to(study / "b.csv")
    before = _primary_hashes(study)
    with pytest.raises(PipelineRunError, match="b.csv is a link"):
        execute_run(plan_run(folder, count_rows=False), snapshot=False)
    assert _primary_hashes(study) == before
    assert not any((folder / "_runs").glob("run-*"))


def test_run_fails_when_a_shared_primary_file_changes(study):
    folder = _variant(study, "z", {"suffix": "z"})

    def leaky_opener(path):
        reviewer = open_stage_reviewer(path, folder)
        with (study / "a.csv").open("a", encoding="utf-8") as fh:
            fh.write("")
        (study / "a.csv").touch()
        return reviewer

    with pytest.raises(PipelineRunError, match="changed shared primary file"):
        execute_run(plan_run(folder, count_rows=False), snapshot=False, opener=leaky_opener)


def test_two_variants_leave_primary_byte_identical(study):
    before = _primary_hashes(study)
    for name, suffix in (("z", "z"), ("y", "y")):
        folder = _variant(study, name, {"suffix": suffix})
        result = execute_run(plan_run(folder))
        assert result.state == "completed", result.error
        out = folder / "b.csv"
        assert out.is_file() and not out.is_symlink()
        assert _column(out) == [f"a-c-{suffix}", f"b-c-{suffix}"]
    assert _primary_hashes(study) == before
    assert _column(study / "b.csv") == ["a-c-m", "b-c-m"]


def test_variant_run_record_and_snapshot(study):
    folder = _variant(study, "z", {"suffix": "z"})
    assert execute_run(plan_run(folder)).state == "completed"
    # The second run has output to protect, so it snapshots it first.
    second = execute_run(plan_run(folder, refresh=True))
    assert second.state == "completed"

    run_yml = yaml.safe_load((folder / "_runs" / second.run_id / "run.yml").read_text(encoding="utf-8"))
    assert run_yml["variant"] == "z"
    assert (folder / run_yml["primary_root"]).resolve() == study.resolve()
    assert run_yml["study"]["root"] is None  # the study is not in a git repository

    assert second.snapshot
    assert [s["name"] for s in list_snapshots(folder)] == [second.snapshot]
    assert not list_snapshots(study)
    snap = read_snapshot(folder, second.snapshot)
    paths = {entry["path"] for entry in snap["files"]}
    assert "b.csv" in paths
    assert "_runs/records/02_more.parquet" in paths
    assert "a.csv" not in paths and "02_more.md" not in paths
    for rel in paths:
        assert not (folder / rel).is_symlink(), rel


def test_variant_changing_an_unused_parameter_matches_primary(study):
    folder = _variant(study, "note", {"note": "b"})
    assert execute_run(plan_run(folder), snapshot=False).state == "completed"
    assert _column(folder / "b.csv") == _column(study / "b.csv")
