"""Tests for CIP-002F step 2: building ``_variants/<name>/`` folders."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from referia.assess.variants import (
    Variant,
    VariantError,
    build_variant_folder,
    load_study_stages,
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


@pytest.fixture
def study(tmp_path: Path) -> Path:
    """01_turns -> 02_extract -> 03_cluster -> 04_grain, all already run."""
    root = tmp_path / "study"
    root.mkdir()
    _write_stage(root, "01_turns", {"output": _csv("turns.csv")})
    _write_stage(root, "02_extract", {
        "parameters": _params(root, "02_extract", {"prompt_variant": "A", "temperature": 0}),
        "input": _csv("turns.csv"),
        "output": _csv("phrases.csv"),
    })
    _write_stage(root, "03_cluster", {
        "parameters": _params(root, "03_cluster", {"n_vq": 75}),
        "input": _csv("phrases.csv"),
        "output": _csv("codebook.csv"),
    })
    _write_stage(root, "04_grain", {"input": _csv("codebook.csv"), "output": _csv("grain.csv")})
    corpus = root / "_data" / "corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    for name in ("turns", "phrases", "codebook", "grain"):
        (corpus / f"{name}.csv").write_text(f"id,v\n1,{name}\n", encoding="utf-8")
    (root / ".gitignore").write_text("_variants/\n", encoding="utf-8")
    return root


K60 = Variant("k60", {"03_cluster": {"n_vq": 60}})


def _files(root: Path) -> set[str]:
    return {
        str(p.relative_to(root))
        for p in root.rglob("*")
        if (p.is_file() or p.is_symlink()) and "_variants" not in p.relative_to(root).parts
    }


def test_link_mode_layout(study):
    folder = build_variant_folder(study, K60, load_study_stages(study))
    assert folder == study / "_variants" / "k60"

    # Configs and stores before the first changed stage are links to the primary.
    for rel in (
        "01_turns.md", "02_extract.md", "03_cluster.md", "04_grain.md",
        "_data/corpus/turns.csv", "_data/corpus/phrases.csv",
        "_data/02_extract/parameters.yml",
    ):
        link = folder / rel
        assert link.is_symlink(), rel
        assert link.resolve() == (study / rel).resolve()

    # The changed stage gets a real parameters file with the variant's value.
    params = folder / "_data/03_cluster/parameters.yml"
    assert params.is_file() and not params.is_symlink()
    assert yaml.safe_load(params.read_text()) == {"n_vq": 60}
    # The primary file is untouched.
    assert yaml.safe_load((study / "_data/03_cluster/parameters.yml").read_text()) == {"n_vq": 75}

    # Owned stages' stores are absent until the variant runs.
    assert not (folder / "_data/corpus/codebook.csv").exists()
    assert not (folder / "_data/corpus/grain.csv").exists()

    record = yaml.safe_load((folder / "variant.yml").read_text())
    assert record["name"] == "k60"
    assert record["mode"] == "link"
    assert record["primary_root"] == str(study.resolve())
    assert record["first_changed_stage"] == "03_cluster"
    assert record["owned_stages"] == ["03_cluster", "04_grain"]
    assert record["set"] == {"03_cluster": {"n_vq": 60}}


def test_primary_gains_only_variants_folder(study):
    before = _files(study)
    build_variant_folder(study, K60, load_study_stages(study))
    assert _files(study) == before
    assert (study / "_variants").is_dir()


def test_copy_mode_makes_real_files(study):
    folder = build_variant_folder(study, K60, load_study_stages(study), mode="copy")
    for rel in ("01_turns.md", "_data/corpus/phrases.csv", "_data/02_extract/parameters.yml"):
        path = folder / rel
        assert path.is_file() and not path.is_symlink(), rel
        assert path.read_bytes() == (study / rel).read_bytes()
    assert not (folder / "_data/corpus/codebook.csv").exists()
    assert yaml.safe_load((folder / "_data/03_cluster/parameters.yml").read_text()) == {"n_vq": 60}
    assert yaml.safe_load((folder / "variant.yml").read_text())["mode"] == "copy"


def test_refused_when_variants_not_git_ignored(study):
    subprocess.run(["git", "init", "-q", str(study)], check=True)
    (study / ".gitignore").unlink()
    with pytest.raises(VariantError, match="not ignored by git"):
        build_variant_folder(study, K60, load_study_stages(study))
    assert not (study / "_variants").exists()


def test_allowed_when_git_ignores_variants(study):
    subprocess.run(["git", "init", "-q", str(study)], check=True)
    build_variant_folder(study, K60, load_study_stages(study))
    assert (study / "_variants" / "k60" / "variant.yml").is_file()


def test_rebuild_keeps_owned_stores_and_refreshes_links(study):
    stages = load_study_stages(study)
    folder = build_variant_folder(study, K60, stages)
    owned = folder / "_data/corpus/codebook.csv"
    owned.write_text("id,v\n1,k60 result\n", encoding="utf-8")
    (folder / "_data/corpus/phrases.csv").unlink()  # a broken link is mended

    build_variant_folder(study, K60, stages)
    assert owned.read_text() == "id,v\n1,k60 result\n"
    assert not owned.is_symlink()
    assert (folder / "_data/corpus/phrases.csv").is_symlink()


def test_rebuild_updates_changed_value(study):
    stages = load_study_stages(study)
    build_variant_folder(study, K60, stages)
    folder = build_variant_folder(study, Variant("k60", {"03_cluster": {"n_vq": 45}}), stages)
    assert yaml.safe_load((folder / "_data/03_cluster/parameters.yml").read_text()) == {"n_vq": 45}


def test_earlier_stage_change_owns_more(study):
    variant = Variant("prompt_b", {"02_extract": {"prompt_variant": "B"}})
    folder = build_variant_folder(study, variant, load_study_stages(study))
    assert (folder / "_data/corpus/turns.csv").is_symlink()
    assert not (folder / "_data/corpus/phrases.csv").exists()
    assert not (folder / "_data/corpus/codebook.csv").exists()
    # Save writes an owned stage's parameters store, so the variant has its own
    # file even where it changes no value.
    params = folder / "_data/03_cluster/parameters.yml"
    assert params.is_file() and not params.is_symlink()
    assert params.read_bytes() == (study / "_data/03_cluster/parameters.yml").read_bytes()
    assert yaml.safe_load((folder / "_data/02_extract/parameters.yml").read_text()) == {
        "prompt_variant": "B",
        "temperature": 0,
    }


def test_row_records_of_shared_stages_are_linked(study):
    records = study / "_runs" / "records"
    records.mkdir(parents=True)
    for stage in ("01_turns", "02_extract", "03_cluster"):
        (records / f"{stage}.parquet").write_bytes(b"x")
    folder = build_variant_folder(study, K60, load_study_stages(study))
    assert (folder / "_runs/records/01_turns.parquet").is_symlink()
    assert (folder / "_runs/records/02_extract.parquet").is_symlink()
    assert not (folder / "_runs/records/03_cluster.parquet").exists()


def test_record_list_parameters_change_only_the_selected_record(study):
    folder_params = study / "_data" / "03_cluster" / "parameters.yml"
    folder_params.write_text(
        yaml.safe_dump([{"run": "a", "n_vq": 10}, {"run": "b", "n_vq": 75}]), encoding="utf-8"
    )
    meta = yaml.safe_load((study / "03_cluster.md").read_text().split("---")[1])
    meta["parameters"].update({"index": "run", "select": "b"})
    _write_stage(study, "03_cluster", {k: v for k, v in meta.items()
                                       if k not in ("layout", "referia_config_version")})
    folder = build_variant_folder(study, K60, load_study_stages(study))
    assert yaml.safe_load((folder / "_data/03_cluster/parameters.yml").read_text()) == [
        {"run": "a", "n_vq": 10},
        {"run": "b", "n_vq": 60},
    ]


def test_variant_that_changes_nothing_is_refused(study):
    with pytest.raises(VariantError, match="changes no parameter value"):
        build_variant_folder(
            study, Variant("same", {"03_cluster": {"n_vq": 75}}), load_study_stages(study)
        )


def test_invalid_variant_and_mode_are_refused(study):
    stages = load_study_stages(study)
    with pytest.raises(VariantError, match="must be letters"):
        build_variant_folder(study, Variant("../escape", {"03_cluster": {"n_vq": 1}}), stages)
    with pytest.raises(VariantError, match="mode"):
        build_variant_folder(study, K60, stages, mode="hardlink")
    assert not (study / "_variants").exists()


def test_store_leaving_the_study_root_is_refused(study):
    _write_stage(study, "04_grain", {
        "input": _csv("codebook.csv"),
        "output": {"type": "csv", "directory": "../shared", "filename": "grain.csv"},
    })
    with pytest.raises(VariantError, match="leaves the study root"):
        build_variant_folder(study, K60, load_study_stages(study))
    assert not (study / "_variants").exists()


def test_absolute_output_of_an_owned_stage_is_refused(study, tmp_path):
    _write_stage(study, "04_grain", {
        "input": _csv("codebook.csv"),
        "output": {"type": "csv", "directory": str(tmp_path / "elsewhere"), "filename": "g.csv"},
    })
    with pytest.raises(VariantError, match="absolute path"):
        build_variant_folder(study, K60, load_study_stages(study))
