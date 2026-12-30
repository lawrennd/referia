"""A variant's settings apply to every stage it changes, connected or not.

``01_copy`` feeds both ``02_more`` (``suffix``) and ``03_next`` (``tail``),
neither of which reads the other. ``04_join`` reads the output of both.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import PipelineRunError, execute_run, plan_run
from referia.assess.variants import (
    Variant,
    VariantError,
    check_variants,
    load_study_stages,
    owned_stages,
    prepare_variants,
    read_variant_manifest,
    variant_freshness,
    variant_statuses,
)

from test_cip002d_pipeline_run import _button, _write_stage
from test_cip002f_runner_write_guard import _column, _primary_hashes
from test_cip002f_two_owned_stages import _template as _chain  # noqa: F401  (fixture)
from test_cip0045_reused_results import _declare, _edit_config, _entry

Q = _entry("q", "z", "u")
OWN = ["02_more", "03_next", "04_join"]


@pytest.fixture(scope="module")
def _template(_chain, tmp_path_factory) -> Path:  # noqa: F811
    root = tmp_path_factory.mktemp("unconnected") / "study"
    shutil.copytree(_chain, root, symlinks=True)

    def read_the_first_stage(meta):
        meta["input"]["filename"] = "a.csv"
        meta["review"][1]["args"]["compute"]["row_args"]["x"] = "copied"

    _edit_config(root, "03_next", read_the_first_stage)
    button = _button("_join", "join", "{{ x }}+{{ y }}", "more")
    button["args"]["compute"]["row_args"]["y"] = "next"
    _write_stage(root, "04_join", {
        "input": {"type": "hstack", "index": "id", "specifications": [
            {"type": "csv", "filename": "b.csv", "index": "id", "columns": ["more"]},
            {"type": "csv", "filename": "c.csv", "index": "id", "columns": ["next"]},
        ]},
        # The graph does not yet see stores under "specifications" (CIP-0023), so name them.
        "grounds": [{"type": "csv", "filename": name, "index": "id"} for name in ("b.csv", "c.csv")],
        "output": {"type": "csv", "filename": "d.csv", "index": "id", "columns": ["join"]},
        "review": [{"type": "Textarea", "field": "join"}, button],
        "execute": ["_join"],
    })
    for sid in ("03_next", "04_join"):
        result = execute_run(plan_run(root, only=sid, refresh=True), snapshot=False)
        assert result.state == "completed", result.error
    assert _column(root / "d.csv")[0] == "a-c-m+a-ct"
    return root


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _runs(folder: Path, **kw) -> list[str]:
    return [s.id for s in plan_run(folder, count_rows=False, **kw).run_stages]


def _run(folder: Path, **kw) -> None:
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error


def _built(study: Path) -> Path:
    _declare(study, Q)
    return prepare_variants(study)[0]


def _mark_stale(folder: Path, *sids: str) -> None:
    manifest = read_variant_manifest(folder)
    for sid in sids:
        manifest["stage_inputs"][sid]["stale"] = "test"
    (folder / "variant.yml").write_text(yaml.safe_dump(manifest), encoding="utf-8")


def test_every_changed_stage_is_owned_and_run(study):
    folder = _built(study)
    before = _primary_hashes(study)
    assert read_variant_manifest(folder)["owned_stages"] == OWN
    assert _runs(folder) == OWN
    _run(folder)
    assert _column(folder / "b.csv")[0] == "a-c-z"
    assert _column(folder / "c.csv")[0] == "a-cu"
    assert _column(folder / "d.csv")[0] == "a-c-z+a-cu"
    assert variant_freshness(folder)["status"] == "current"
    assert _primary_hashes(study) == before


def test_one_changed_stage_owns_only_its_own_path(study):
    stages = load_study_stages(study)
    one = Variant("a", {"02_more": {"suffix": "z"}})
    assert owned_stages(stages, one) == ["02_more", "04_join"]
    # A value the primary already has is not a change.
    same = Variant("b", {"02_more": {"suffix": "m"}, "03_next": {"tail": "u"}})
    assert owned_stages(stages, same) == ["03_next", "04_join"]


@pytest.mark.parametrize("sid", ["02_more", "03_next"])
def test_a_default_run_covers_whichever_path_is_out_of_date(study, sid):
    folder = _built(study)
    _run(folder)
    _mark_stale(folder, sid)
    assert _runs(folder) == [sid, "04_join"]
    _mark_stale(folder, "02_more", "03_next")
    assert _runs(folder) == OWN


def test_a_run_can_name_any_owned_stage(study):
    folder = _built(study)
    assert _runs(folder, only="03_next") == ["03_next"]
    assert _runs(folder, from_stage="03_next") == ["03_next", "04_join"]
    assert _runs(folder, to="03_next") == ["03_next"]
    for kw in ({"only": "01_copy"}, {"from_stage": "01_copy"}):
        with pytest.raises(PipelineRunError, match="shares the stores of 01_copy"):
            plan_run(folder, count_rows=False, **kw)


def test_to_a_stage_that_is_not_out_of_date(study):
    folder = _built(study)
    _run(folder)
    _mark_stale(folder, "03_next")
    assert _runs(folder, to="02_more") == ["02_more"]


def _as_built_before(study: Path, monkeypatch) -> Path:
    """The folder as referia built it when only the first changed stage counted."""
    from referia.assess import variants

    def first_path_only(stages, variant):
        first = variants.first_changed_stage(stages, variant)
        return [s for s in stages.order if s in stages.descendants(first) | {first}]

    with monkeypatch.context() as m:
        m.setattr(variants, "owned_stages", first_path_only)
        folder = _built(study)
    assert read_variant_manifest(folder)["owned_stages"] == ["02_more", "04_join"]
    assert (folder / "c.csv").is_symlink()
    return folder


def test_a_folder_built_before_the_fix_is_not_current(study, monkeypatch):
    folder = _as_built_before(study, monkeypatch)
    _run(folder)
    assert _column(folder / "d.csv")[0] == "a-c-z+a-ct"
    fresh = variant_freshness(folder)
    assert fresh["status"] == "out_of_date"
    assert fresh["changed"] == [
        "03_next: its settings were not applied; rebuild the variant folder"
    ]
    assert fresh["stale_stages"] == ["03_next", "04_join"]
    assert fresh["rerun_from"] == "03_next"
    assert variant_statuses(study)[0]["status"] == "out_of_date"

    before = _primary_hashes(study)
    prepare_variants(study)
    assert not (folder / "c.csv").exists()
    assert not (folder / "_data/03_next/parameters.yml").is_symlink()
    assert _runs(folder) == ["03_next", "04_join"]
    # 04_join holds rows made from the primary's c.csv; a plain run would skip them.
    changed = variant_freshness(folder)["changed"]
    assert any(c.startswith("04_join") and "--refresh" in c for c in changed)
    _run(folder, refresh=True)
    assert _column(folder / "d.csv")[0] == "a-c-z+a-cu"
    assert variant_freshness(folder)["status"] == "current"
    assert _primary_hashes(study) == before


def test_a_folder_built_before_the_fix_and_never_run(study, monkeypatch):
    fresh = variant_freshness(_as_built_before(study, monkeypatch))
    assert fresh["status"] == "not_run"
    assert any(c.startswith("03_next: its settings were not applied") for c in fresh["changed"])


def test_reuse_with_two_changed_paths(study):
    _declare(study, _entry("z", "z"), {**Q, "reuse": "z"})
    z = prepare_variants(study, ["z"])[0]
    _run(z)
    folder = prepare_variants(study, ["q"])[0]
    manifest = read_variant_manifest(folder)
    assert manifest["reused_stages"] == {"02_more": "z"}
    assert manifest["owned_stages"] == ["03_next", "04_join"]
    _run(folder)
    assert _column(folder / "d.csv")[0] == "a-c-z+a-cu"
    fresh = variant_freshness(folder)
    assert (fresh["status"], fresh["changed"]) == ("current", [])
    assert os.path.samefile(folder / "b.csv", z / "b.csv")


def test_primary_only_is_checked_on_every_path(study):
    # Only 03_next, which is not the first changed stage, leads to 05_extra.
    _write_stage(study, "05_extra", {
        "variants": "primary_only",
        "input": {"type": "csv", "filename": "c.csv", "index": "id"},
        "output": {"type": "csv", "filename": "e.csv", "index": "id"},
    })
    _write_stage(study, "06_after", {
        "input": {"type": "csv", "filename": "e.csv", "index": "id"},
        "output": {"type": "csv", "filename": "g.csv", "index": "id"},
    })
    with pytest.raises(VariantError, match="primary-only stage '05_extra'"):
        check_variants(load_study_stages(study), [Variant("q", Q["set"])])
