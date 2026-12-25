"""Tests for CIP-002F step 6: ``referia run --variant/--all-variants`` and ``referia variants``."""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pytest
import yaml

import referia.assess.pipeline_run as pr
from referia.assess.runner import acquire_run_lock
from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    VariantError,
    remove_variant_folder,
    variant_statuses,
)
from referia.cli import main as cli_main

from test_cip002f_runner_write_guard import _column, _primary, _primary_hashes

VARIANTS = [
    {"name": "z", "set": {"02_more": {"suffix": "z"}}},
    {"name": "y", "set": {"02_more": {"suffix": "y"}}},
]


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    root = _primary(tmp_path_factory.mktemp("template") / "study")
    path = root / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(VARIANTS, sort_keys=False), encoding="utf-8")
    return root


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _cli(args, capsys):
    with pytest.raises(SystemExit) as exc:
        cli_main(args)
    out = capsys.readouterr()
    return exc.value.code, out.out, out.err


def _cli_ok(args, capsys) -> str:
    cli_main(args)
    return capsys.readouterr().out


def _run(args, capsys):
    return _cli(["run", *args], capsys)


def _as_external(monkeypatch):
    """Mark every counted button as calling an external service."""
    real = pr.plan_run

    def plan_run(*a, **k):
        plan = real(*a, **k)
        for stage in plan.stages:
            stage.buttons = [dataclasses.replace(b, has_external_effect=True) for b in stage.buttons]
        return plan

    monkeypatch.setattr(pr, "plan_run", plan_run)


def test_variant_dry_run_lists_owned_stages_only(study, capsys):
    code, out, _ = _run(["--root", str(study), "--variant", "z", "--to", "02_more",
                         "--dry-run", "--format", "json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data["variant"] == "z"
    assert [s["id"] for s in data["stages"] if s["run"]] == ["02_more"]
    assert Path(data["root"]) == (study / "_variants" / "z").resolve()
    # --dry-run builds the folder, so the plan has something to read.
    assert (study / "_variants" / "z" / "variant.yml").is_file()


def test_variant_from_shared_stage_is_an_error(study, capsys):
    code, _, err = _run(["--root", str(study), "--variant", "z", "--from", "01_copy",
                         "--dry-run"], capsys)
    assert code == 2
    assert "shares the stores of 01_copy" in err


def test_unknown_variant_is_an_error(study, capsys):
    code, _, err = _run(["--root", str(study), "--variant", "nope", "--dry-run"], capsys)
    assert code == 2
    assert "unknown variant(s) nope" in err
    assert not (study / "_variants").exists()


def test_variant_and_all_variants_together_is_an_argument_error(study, capsys):
    code, _, err = _run(["--root", str(study), "--variant", "z", "--all-variants"], capsys)
    assert code == 2
    assert "not allowed with argument" in err


def test_all_variants_dry_run_reports_external_counts(study, capsys, monkeypatch):
    _as_external(monkeypatch)
    code, out, _ = _run(["--root", str(study), "--all-variants", "--dry-run",
                         "--format", "json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert [v["name"] for v in data["variants"]] == ["z", "y"]
    assert [v["n_external_rows"] for v in data["variants"]] == [2, 2]
    assert data["n_external_rows"] == 4

    code, out, _ = _run(["--root", str(study), "--all-variants", "--dry-run"], capsys)
    assert code == 0
    assert "Variant z" in out and "Variant y" in out
    assert out.count("Rows calling an external service: 2") == 2
    assert "Total rows calling an external service: 4" in out


def test_all_variants_asks_once_for_total(study, capsys, monkeypatch):
    _as_external(monkeypatch)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    code, _, err = _run(["--root", str(study), "--all-variants"], capsys)
    assert code == 2
    assert "4 row(s) across 2 variants would call an external service" in err


def test_variant_run_writes_only_the_variant(study, capsys):
    before = _primary_hashes(study)
    code, out, _ = _run(["--root", str(study), "--variant", "z"], capsys)
    assert code == 0, out
    assert _column(study / "_variants" / "z" / "b.csv") == ["a-c-z", "b-c-z"]
    assert _primary_hashes(study) == before


def test_all_variants_runs_each_in_turn(study, capsys):
    before = _primary_hashes(study)
    code, out, _ = _run(["--root", str(study), "--all-variants", "--format", "json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert [(v["name"], v["state"]) for v in data["variants"]] == [
        ("z", "completed"), ("y", "completed"),
    ]
    for name in ("z", "y"):
        assert _column(study / "_variants" / name / "b.csv") == [f"a-c-{name}", f"b-c-{name}"]
    assert _primary_hashes(study) == before


def test_all_variants_stops_at_first_failure(study, capsys, monkeypatch):
    real = pr.execute_run
    calls = []

    def execute_run(plan, **kw):
        calls.append(plan.variant["name"])
        result = real(plan, **kw)
        result.state = "failed"
        return result

    monkeypatch.setattr(pr, "execute_run", execute_run)
    code, out, _ = _run(["--root", str(study), "--all-variants"], capsys)
    assert code == 1
    assert calls == ["z"]
    assert "pass --allow-partial to run the rest" in out

    calls.clear()
    code, _, _ = _run(["--root", str(study), "--all-variants", "--allow-partial"], capsys)
    assert code == 1
    assert calls == ["z", "y"]


def test_all_variants_refuses_run_id(study, capsys):
    code, _, err = _run(["--root", str(study), "--all-variants", "--run-id", "r1"], capsys)
    assert code == 2
    assert "--run-id" in err


def test_variant_run_from_inside_a_variant_folder_is_refused(study, capsys):
    _run(["--root", str(study), "--variant", "z", "--dry-run"], capsys)
    code, _, err = _run(["--root", str(study / "_variants" / "z"), "--variant", "z",
                         "--dry-run"], capsys)
    assert code == 2
    assert "is a variant folder" in err


def test_variants_list(study, capsys):
    out = _cli_ok(["variants", "--root", str(study), "list"], capsys)
    assert "z  from 02_more  mode -" in out and "not built" in out

    _run(["--root", str(study), "--variant", "z"], capsys)
    out = _cli_ok(["variants", "--root", str(study), "--format", "json", "list"], capsys)
    entries = {e["name"]: e for e in json.loads(out)}
    assert entries["z"]["mode"] == "link"
    assert entries["z"]["state"] == "completed"
    assert entries["z"]["last_run"]["run_id"]
    assert entries["y"]["built"] is False and entries["y"]["state"] == "not built"


def test_variants_list_shows_undeclared_folders(study):
    path = study / DEFAULT_VARIANTS_FILE
    path.write_text(yaml.safe_dump([VARIANTS[0]]), encoding="utf-8")
    from referia.assess.variants import prepare_variants
    prepare_variants(study, ["z"])
    path.write_text(yaml.safe_dump([VARIANTS[1]]), encoding="utf-8")
    entries = {e["name"]: e for e in variant_statuses(study)}
    assert entries["z"]["declared"] is False and entries["z"]["built"] is True
    assert entries["z"]["first_changed_stage"] == "02_more"
    assert entries["y"]["declared"] is True


def test_variants_clean_removes_folder_and_keeps_primary(study, capsys):
    _run(["--root", str(study), "--variant", "z"], capsys)
    folder = study / "_variants" / "z"
    assert any(p.is_symlink() for p in folder.rglob("*"))
    before = _primary_hashes(study)

    code, _, err = _cli(["variants", "--root", str(study), "clean", "z"], capsys)
    assert code == 2 and "pass --yes" in err
    assert folder.is_dir()

    assert "Removed" in _cli_ok(["variants", "--root", str(study), "clean", "z", "--yes"], capsys)
    assert not folder.exists()
    assert _primary_hashes(study) == before


def test_clean_refuses_unsafe_targets(study, tmp_path):
    with pytest.raises(VariantError, match="not a variant name"):
        remove_variant_folder(study, "../study")
    (study / "_variants").mkdir()
    (study / "_variants" / "plain").mkdir()
    with pytest.raises(VariantError, match="not a variant folder"):
        remove_variant_folder(study, "plain")
    (study / "_variants" / "linked").symlink_to(study, target_is_directory=True)
    with pytest.raises(VariantError, match="is a link"):
        remove_variant_folder(study, "linked")
    assert (study / "01_copy.md").is_file()


def test_clean_refuses_while_a_run_is_active(study):
    from referia.assess.variants import prepare_variants
    (folder,) = prepare_variants(study, ["z"])
    with acquire_run_lock(folder, run_id="busy"):
        with pytest.raises(VariantError, match="is active"):
            remove_variant_folder(study, "z")
    assert folder.is_dir()

