"""CIP-0045 step 1: variants that reuse another variant's results.

The study has ``01_copy`` (shared), ``02_more`` (``suffix``) and ``03_next``
(``tail``). ``zt`` has the same ``suffix`` as ``z``, so it can reuse ``z``'s
``02_more`` and needs only its own ``03_next``.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import PipelineRunError, execute_run, plan_run
from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    STAGE_INPUTS_KEY,
    VariantError,
    check_variants,
    load_study_stages,
    load_variants,
    prepare_variants,
    read_variant_manifest,
    remove_variant_folder,
    stage_input_hashes,
    variant_freshness,
    variant_statuses,
)
from referia.cli import main as cli_main
from referia.web.routes import _variants_table_html

from test_cip002f_inherited_inputs import _inherit_input
from test_cip002f_runner_write_guard import _column
from test_cip002f_two_owned_stages import _template  # noqa: F401  (fixture)

RESULTS = ("b.csv", "_runs/records/02_more.parquet")


def _entry(name: str, suffix: str, tail: str | None = None, **extra) -> dict:
    changes: dict = {"02_more": {"suffix": suffix}}
    if tail:
        changes["03_next"] = {"tail": tail}
    return {"name": name, "set": changes, **extra}


Z = _entry("z", "z")
ZT = _entry("zt", "z", "u", reuse="z")
ZT_BY_HAND = _entry("zt", "z", "u")


def _declare(study: Path, *entries: dict) -> None:
    path = study / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(list(entries), sort_keys=False), encoding="utf-8")


@pytest.fixture
def study(_template, tmp_path) -> Path:  # noqa: F811
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _run(folder: Path, **kw):
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error
    return result


def _link(folder: Path, source: Path) -> None:
    """Link ``02_more``'s results in *folder* to those in *source*, as people do by hand."""
    for rel in RESULTS:
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.unlink(missing_ok=True)
        target.symlink_to(source / rel)


def _by_hand(study: Path) -> tuple[Path, Path]:
    """``z`` and ``zt`` run, with ``zt`` reading ``z``'s ``02_more`` through links."""
    _declare(study, Z, ZT_BY_HAND)
    z, zt = prepare_variants(study)
    _run(z)
    _link(zt, z)
    # The source's record is copied too, or the stage would read as not run.
    manifest = read_variant_manifest(zt)
    record = read_variant_manifest(z)[STAGE_INPUTS_KEY]["02_more"]
    manifest[STAGE_INPUTS_KEY] = {"02_more": {**record, "run_id": "reuse-z"}}
    (zt / "variant.yml").write_text(yaml.safe_dump(manifest))
    _run(zt, from_stage="03_next")
    return z, zt


def _declared(study: Path) -> tuple[Path, Path]:
    _declare(study, Z, ZT)
    z, _ = prepare_variants(study)
    _run(z)
    zt = prepare_variants(study, ["zt"])[0]
    _run(zt)
    return z, zt


def _edit(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    first = lines[1].split(",")
    first[1] = "changed"
    path.write_text("\n".join([lines[0], ",".join(first), *lines[2:]]) + "\n", encoding="utf-8")


def _rerun_source(study: Path, z: Path) -> None:
    """Rerun ``02_more`` in ``z`` so that its results differ and ``z`` is current."""
    _edit(study / "a.csv")
    _run(z, refresh=True)
    assert variant_freshness(z)["status"] == "current"


BOTH = pytest.mark.parametrize("make", [_by_hand, _declared])


# --- Freshness, for links made by hand and for declared reuse ---


@BOTH
def test_current_while_the_reused_results_are_unchanged(study, make):
    _, zt = make(study)
    fresh = variant_freshness(zt)
    assert (fresh["status"], fresh["changed"]) == ("current", [])
    assert fresh["reused"] == {"02_more": "z"}
    assert _column(zt / "c.csv")[0] == "a-c-zu"
    recorded = read_variant_manifest(zt)[STAGE_INPUTS_KEY]["03_next"]["inputs"]
    assert "b.csv" in recorded


@BOTH
def test_out_of_date_once_the_source_reran(study, make):
    z, zt = make(study)
    _rerun_source(study, z)
    fresh = variant_freshness(zt)
    assert fresh["status"] == "out_of_date"
    assert fresh["changed"] == ["b.csv (reused from z)"]
    assert (fresh["stale_stages"], fresh["rerun_from"]) == (["03_next"], "03_next")
    prepare_variants(study, ["zt"])
    _run(zt, refresh=True)
    assert variant_freshness(zt)["status"] == "current"
    assert _column(zt / "c.csv")[0] == "changed-zu"


@BOTH
def test_out_of_date_when_only_the_reused_results_changed(study, make):
    """The fault as found: a rerun gave other results from the same inputs."""
    z, zt = make(study)
    _edit(z / "b.csv")
    fresh = variant_freshness(zt)
    assert (fresh["status"], fresh["changed"]) == ("out_of_date", ["b.csv (reused from z)"])


@BOTH
def test_out_of_date_while_the_source_is(study, make):
    _, zt = make(study)
    _edit(study / "a.csv")
    fresh = variant_freshness(zt)
    assert fresh["status"] == "out_of_date"
    assert fresh["changed"] == ["02_more: out of date in z"]
    # The stage to rerun here is its own; the reused one is rerun in z.
    assert fresh["rerun_from"] == "03_next"


@BOTH
def test_a_later_stage_of_the_source_does_not_matter(study, make):
    z, zt = make(study)
    manifest = yaml.safe_load((z / "variant.yml").read_text())
    manifest[STAGE_INPUTS_KEY]["03_next"]["stale"] = "test"
    (z / "variant.yml").write_text(yaml.safe_dump(manifest))
    assert variant_freshness(z)["status"] == "out_of_date"
    assert variant_freshness(zt)["status"] == "current"


@BOTH
def test_a_record_from_before_reuse_was_tracked(study, make):
    z, zt = make(study)
    manifest = yaml.safe_load((zt / "variant.yml").read_text())
    del manifest[STAGE_INPUTS_KEY]["03_next"]["inputs"]["b.csv"]
    (zt / "variant.yml").write_text(yaml.safe_dump(manifest))
    # Runs record their start in whole seconds, and these two share one.
    os.utime(z / "b.csv", (1_000_000_000, 1_000_000_000))
    assert variant_freshness(zt)["status"] == "current"

    _rerun_source(study, z)
    assert variant_freshness(zt)["changed"] == ["b.csv (reused from z)"]

    manifest[STAGE_INPUTS_KEY]["03_next"]["run_id"] = "no-such-run"
    (zt / "variant.yml").write_text(yaml.safe_dump(manifest))
    assert variant_freshness(zt)["status"] == "out_of_date"


@BOTH
def test_listings_agree(study, make, capsys):
    z, _ = make(study)
    _rerun_source(study, z)
    entry = {e["name"]: e for e in variant_statuses(study)}["zt"]
    assert entry["status"] == "out_of_date"
    assert entry["reused"] == {"02_more": "z"}

    cli_main(["variants", "--root", str(study), "list"])
    text = capsys.readouterr().out
    assert "changed: b.csv (reused from z)" in text
    assert "reused: 02_more from z" in text
    cli_main(["variants", "--root", str(study), "--format", "json", "list"])
    data = {e["name"]: e for e in json.loads(capsys.readouterr().out)}
    assert data["zt"]["changed"] == entry["changed"]
    page = _variants_table_html(variant_statuses(study))
    assert "b.csv (reused from z)" in page and "02_more reused from z" in page


def test_a_chain_of_links_is_followed(study):
    _declare(study, Z, ZT_BY_HAND, _entry("zv", "z", "v"))
    z, zt, zv = prepare_variants(study)
    _run(z)
    _link(zt, z)
    _link(zv, zt)
    _run(zv, from_stage="03_next")
    assert variant_freshness(zv)["reused"] == {"02_more": "z"}
    assert variant_freshness(zv)["status"] == "current"
    _rerun_source(study, z)
    assert variant_freshness(zv)["changed"] == ["b.csv (reused from z)"]


def test_links_that_lead_nowhere_are_reported(study, tmp_path):
    z, zt = _by_hand(study)
    outside = tmp_path / "b.csv"
    shutil.copy(z / "b.csv", outside)
    link = zt / "b.csv"

    link.unlink()
    link.symlink_to(outside)
    assert "02_more: linked to results outside the study" in variant_freshness(zt)["changed"]

    link.unlink()
    link.symlink_to(study / "_variants" / "gone" / "b.csv")
    entries = {e["name"]: e for e in variant_statuses(study)}
    assert entries["zt"]["status"] == "out_of_date"
    assert "02_more: the results linked from gone are missing" in entries["zt"]["changed"]
    assert entries["z"]["status"] == "current"

    link.unlink()
    link.symlink_to(link)
    assert variant_freshness(zt)["status"] == "out_of_date"


def test_links_to_results_with_other_settings_are_reported(study):
    _declare(study, _entry("y", "y"), ZT_BY_HAND)
    y, zt = prepare_variants(study)
    _run(y)
    _link(zt, y)
    _run(zt, from_stage="03_next")
    fresh = variant_freshness(zt)
    assert fresh["status"] == "out_of_date"
    assert "02_more: settings differ from those of y" in fresh["changed"]


def test_links_to_a_variant_whose_manifest_cannot_be_read_are_reported(study):
    z, zt = _by_hand(study)
    (z / "variant.yml").write_text("- not a mapping\n", encoding="utf-8")
    fresh = variant_freshness(zt)
    assert fresh["status"] == "out_of_date"
    assert "02_more: the state of z cannot be read" in fresh["changed"]


def test_variants_that_link_to_each_other_are_not_current(study):
    _declare(study, Z, {**Z, "name": "zt"})
    z, zt = prepare_variants(study)
    _run(z)
    _link(zt, z)
    _run(zt, from_stage="03_next")
    (z / "c.csv").unlink()
    (z / "c.csv").symlink_to(zt / "c.csv")
    fresh = variant_freshness(z)
    assert fresh["status"] == "out_of_date"
    assert fresh["reused"] == {"03_next": "zt"}


def test_a_stage_no_longer_in_the_study_is_ignored(study):
    _, zt = _by_hand(study)
    manifest = yaml.safe_load((zt / "variant.yml").read_text())
    manifest["owned_stages"].append("04_gone")
    (zt / "variant.yml").write_text(yaml.safe_dump(manifest))
    fresh = variant_freshness(zt)
    assert (fresh["status"], fresh["reused"]) == ("current", {"02_more": "z"})


# --- Declaring reuse ---


@pytest.mark.parametrize(
    "entries, message",
    [
        ([Z, _entry("zt", "z", "u", reuse="nope")], "unknown variant 'nope'"),
        ([_entry("zt", "z", "u", reuse="zt")], "reuses itself"),
        ([_entry("a", "z", "u", reuse="b"), _entry("b", "z", "v", reuse="a")], "in a circle"),
        ([Z, _entry("yt", "y", "u", reuse="z")], "shares nothing with 'z'"),
        ([Z, _entry("z2", "z", reuse="z")], "same settings as 'z'"),
    ],
)
def test_reuse_that_makes_no_sense_is_refused(study, entries, message):
    _declare(study, *entries)
    with pytest.raises(VariantError, match=message):
        check_variants(load_study_stages(study), load_variants(study))


def test_reuse_must_be_a_name(study):
    _declare(study, Z, _entry("zt", "z", "u", reuse=["z"]))
    with pytest.raises(VariantError, match="reuse must name one variant"):
        load_variants(study)


def test_a_declared_variant_owns_only_what_differs(study):
    z, zt = _declared(study)
    manifest = read_variant_manifest(zt)
    assert manifest["owned_stages"] == ["03_next"]
    assert manifest["reuse"] == "z"
    assert manifest["reused_stages"] == {"02_more": "z"}
    for rel in (*RESULTS, "_data/02_more/parameters.yml"):
        assert (zt / rel).resolve() == (z / rel).resolve(), rel
    before = (z / "b.csv").read_bytes()
    with pytest.raises(PipelineRunError, match="reuses the results of 02_more from variant 'z'"):
        plan_run(zt, from_stage="02_more", count_rows=False)
    assert (z / "b.csv").read_bytes() == before


def test_copy_mode(study):
    from referia.assess.variants import build_variant_folder

    _declare(study, Z, ZT)
    stages, declared = load_study_stages(study), load_variants(study)
    z = build_variant_folder(study, declared[0], stages, mode="copy")
    _run(z)
    zt = build_variant_folder(study, declared[1], stages, mode="copy", declared=declared)
    _run(zt)
    assert not (zt / "b.csv").is_symlink()
    assert variant_freshness(zt)["status"] == "current"
    _edit(study / "a.csv")
    prepare_variants(study, ["z"])
    _run(z, refresh=True)
    assert variant_freshness(zt)["changed"] == ["b.csv (reused from z)"]
    prepare_variants(study, ["zt"])
    assert (zt / "b.csv").read_bytes() == (z / "b.csv").read_bytes()
    _run(zt, refresh=True)
    assert variant_freshness(zt)["status"] == "current"


def test_the_source_must_be_built_with_its_declared_settings(study):
    _declare(study, Z, ZT)
    with pytest.raises(VariantError, match="'z' has not been built; run it first"):
        prepare_variants(study, ["zt"])
    assert not (study / "_variants" / "zt").exists()
    prepare_variants(study, ["z"])
    _declare(study, _entry("z", "w"), _entry("zt", "w", "u", reuse="z"))
    with pytest.raises(VariantError, match="'z' was built with other settings; run it first"):
        prepare_variants(study, ["zt"])


def test_declaring_reuse_for_hand_made_links_keeps_the_results(study):
    _, zt = _by_hand(study)
    results = (zt / "c.csv").read_bytes()
    _declare(study, Z, ZT)
    prepare_variants(study, ["zt"])
    assert read_variant_manifest(zt)["owned_stages"] == ["03_next"]
    assert variant_freshness(zt)["status"] == "current"
    assert (zt / "c.csv").read_bytes() == results


def test_a_variants_own_results_are_not_replaced(study):
    _declare(study, Z, ZT_BY_HAND)
    for folder in prepare_variants(study):
        _run(folder)
    zt = study / "_variants" / "zt"
    _edit(zt / "b.csv")
    before = (zt / "b.csv").read_bytes()
    _declare(study, Z, ZT)
    with pytest.raises(VariantError, match="has its own results for 02_more"):
        prepare_variants(study)
    assert (zt / "b.csv").read_bytes() == before


def test_a_variants_own_identical_results_become_links(study):
    _declare(study, Z, ZT_BY_HAND)
    z, zt = prepare_variants(study)
    _run(z)
    _run(zt)
    # Row records hold run times, so only a copy of them is identical.
    shutil.copy(z / RESULTS[1], zt / RESULTS[1])
    before = {rel: (z / rel).read_bytes() for rel in RESULTS}
    assert (zt / "b.csv").read_bytes() == before["b.csv"]
    _declare(study, Z, ZT)
    prepare_variants(study, ["zt"])
    for rel, content in before.items():
        assert (zt / rel).resolve() == (z / rel).resolve(), rel
        assert (z / rel).read_bytes() == content, rel
    # 03_next ran before the reuse was declared, so its record has no hash of b.csv
    # and the file's age decides. Ages are set here: runs may start in the same second.
    os.utime(z / "b.csv", (1_000_000_000, 1_000_000_000))
    assert variant_freshness(zt)["changed"] == []
    assert variant_freshness(zt)["status"] == "current"
    os.utime(z / "b.csv", (4_000_000_000, 4_000_000_000))
    assert variant_freshness(zt)["changed"] == ["b.csv (reused from z)"]


def _edit_config(study: Path, stage: str, change) -> None:
    path = study / f"{stage}.md"
    meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])
    change(meta)
    path.write_text(
        "---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8"
    )


def test_a_reused_file_that_an_own_stage_also_writes_is_refused(study):
    def write_the_same_file(meta):
        meta["output"]["filename"] = "b.csv"

    _edit_config(study, "03_next", write_the_same_file)
    _declare(study, Z, ZT)
    with pytest.raises(VariantError, match="cannot reuse b.csv: a stage of its own writes"):
        prepare_variants(study)
    assert not (study / "_variants" / "zt").exists()


def test_parameters_of_a_reused_stage_are_left_to_the_source(study):
    _inherit_input(study, "03_next", "02_more")
    _declare(study, Z, ZT)
    prepare_variants(study, ["z"])
    zt = prepare_variants(study, ["zt"])[0]
    assert (zt / "_data/02_more/parameters.yml").exists()
    inputs = stage_input_hashes(zt, "03_next")
    assert "b.csv" in inputs
    assert "_data/02_more/parameters.yml" not in inputs


def test_no_longer_reusing_leaves_the_stage_to_the_variant(study):
    z, zt = _declared(study)
    source = (z / "b.csv").read_bytes()
    _declare(study, Z, ZT_BY_HAND)
    prepare_variants(study, ["zt"])
    assert not (zt / "b.csv").exists() and not (zt / "b.csv").is_symlink()
    assert not (zt / "_data" / "02_more" / "parameters.yml").is_symlink()
    assert variant_freshness(zt)["status"] != "current"
    _run(zt, refresh=True)
    assert variant_freshness(zt)["status"] == "current"
    assert (z / "b.csv").read_bytes() == source


def test_reuse_through_another_variant_names_the_one_that_ran(study):
    _declare(study, Z, ZT, _entry("zv", "z", "v", reuse="zt"))
    z, zt, zv = prepare_variants(study)
    assert read_variant_manifest(zv)["reused_stages"] == {"02_more": "z"}


@BOTH
def test_a_folder_in_use_cannot_be_removed(study, make):
    z, zt = make(study)
    with pytest.raises(VariantError, match="reused by zt"):
        remove_variant_folder(study, "z")
    assert (z / "b.csv").is_file()
    remove_variant_folder(study, "zt")
    remove_variant_folder(study, "z")


def test_removal_looks_past_folders_it_cannot_read(study):
    z, zt = _by_hand(study)
    (zt / "variant.yml").write_text("- not a mapping\n", encoding="utf-8")
    (zt / "loop").symlink_to(zt / "loop")
    with pytest.raises(VariantError, match="reused by zt"):
        remove_variant_folder(study, "z")
    assert (z / "b.csv").is_file()
    for rel in RESULTS:
        (zt / rel).unlink()
    remove_variant_folder(study, "z")
    assert not z.exists()


# --- Runs of several variants ---


def _cli(*args) -> int:
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", *args])
    return int(exc.value.code or 0)


def test_all_variants_runs_the_source_first(study, capsys):
    _declare(study, ZT, Z)  # the source is declared last, and nothing is built
    assert _cli("--root", str(study), "--all-variants", "--dry-run") == 0
    assert _cli("--root", str(study), "--all-variants", "--yes") == 0
    out = capsys.readouterr().out
    assert out.index("Variant z is current") < out.index("Variant zt is current")
    assert _column(study / "_variants" / "zt" / "c.csv") == ["a-c-zu", "b-c-zu"]


def test_a_variant_is_not_run_on_a_source_that_failed(study, capsys, monkeypatch):
    _declare(study, Z, ZT)
    from referia.assess import pipeline_run

    real = pipeline_run.execute_run

    def fail_z(plan, **kw):
        if plan.root.name == "z":
            raise PipelineRunError("stopped by the test")
        return real(plan, **kw)

    monkeypatch.setattr(pipeline_run, "execute_run", fail_z)
    assert _cli("--root", str(study), "--all-variants", "--yes", "--allow-partial") == 1
    assert "zt: reuses z, which did not finish" in capsys.readouterr().err
    assert not (study / "_variants" / "zt" / "c.csv").exists()


@pytest.mark.parametrize("yes", [False, True])
def test_calls_found_after_the_source_ran_need_confirming(study, capsys, monkeypatch, yes):
    _declare(study, Z, ZT)
    from referia.assess import pipeline_run

    real = pipeline_run.plan_run

    def plan_with_calls(root, **kw):
        plan = real(root, **kw)
        if plan.root.name == "zt" and (plan.root.parent / "z" / "c.csv").exists():
            plan.stages[-1].uncounted_external = True
        return plan

    monkeypatch.setattr(pipeline_run, "plan_run", plan_with_calls)
    code = _cli("--root", str(study), "--all-variants", *(["--yes"] if yes else []))
    captured = capsys.readouterr()
    assert "Planned again after z" in captured.out
    assert (code == 0) is yes
    assert ("more than was confirmed" in captured.err) is not yes
    assert (study / "_variants" / "zt" / "c.csv").exists() is yes


def test_one_variant_whose_source_has_not_run_is_refused(study, capsys):
    _declare(study, Z, ZT)
    prepare_variants(study, ["z"])
    assert _cli("--root", str(study), "--variant", "zt", "--yes") == 2
