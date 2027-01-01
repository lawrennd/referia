"""Tests for CIP-002F step 6: reporting variants whose shared inputs changed."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    STAGE_INPUTS_KEY,
    Variant,
    build_variant_folder,
    load_study_stages,
    read_variant_manifest,
    variant_freshness,
    variant_status,
    variant_statuses,
)
from referia.cli import main as cli_main

from test_cip002f_runner_write_guard import _column, _primary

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


def _build(study: Path, name: str = "z", suffix: str = "z", mode: str = "link") -> Path:
    return build_variant_folder(
        study, Variant(name, {"02_more": {"suffix": suffix}}), load_study_stages(study), mode=mode
    )


def _run(folder: Path, **kw):
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error
    return result


def _edit_a(study: Path) -> None:
    path = study / "a.csv"
    lines = path.read_text(encoding="utf-8").splitlines()
    head, first = lines[0], lines[1].split(",")
    first[1] = "changed"
    path.write_text("\n".join([head, ",".join(first), *lines[2:]]) + "\n", encoding="utf-8")


def test_not_run_until_the_variant_runs(study):
    folder = _build(study)
    assert variant_status(study, "z") == "not_run"
    assert variant_status(study, "y") == "not_run"  # not built either
    result = _run(folder)
    assert [s.current for s in result.stages] == [True]
    assert variant_status(study, "z") == "current"
    recorded = read_variant_manifest(folder)[STAGE_INPUTS_KEY]["02_more"]
    assert set(recorded["inputs"]) == {"02_more.md", "a.csv", "_data/02_more/parameters.yml"}


def test_changing_an_upstream_shared_store_marks_the_variant_out_of_date(study):
    _run(_build(study))
    _edit_a(study)
    fresh = variant_freshness(study / "_variants" / "z")
    assert fresh["status"] == "out_of_date"
    assert fresh["changed"] == ["a.csv"]
    assert fresh["rerun_from"] == "02_more"


def test_changing_a_store_downstream_of_the_first_changed_stage_does_not(study):
    _run(_build(study))
    with (study / "b.csv").open("a", encoding="utf-8") as fh:
        fh.write("extra,row\n")
    assert variant_status(study, "z") == "current"


def test_changing_the_primary_parameters_or_stage_config_marks_it_out_of_date(study):
    _run(_build(study))
    params = study / "_data" / "02_more" / "parameters.yml"
    data = yaml.safe_load(params.read_text(encoding="utf-8"))
    data[0]["note"] = "b"
    params.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert variant_freshness(study / "_variants" / "z")["changed"] == [
        "_data/02_more/parameters.yml"
    ]


def test_rerun_without_refresh_keeps_it_out_of_date_and_refresh_makes_it_current(study):
    folder = _build(study)
    _run(folder)
    _edit_a(study)
    # Filled rows are kept, so the results still come from the old a.csv.
    result = _run(folder)
    assert [s.current for s in result.stages] == [False]
    assert variant_status(study, "z") == "out_of_date"
    result = _run(folder, refresh=True)
    assert [s.current for s in result.stages] == [True]
    assert variant_status(study, "z") == "current"
    assert _column(folder / "b.csv")[0] == "changed-z"


def test_rebuilding_keeps_the_record_unless_the_variant_changed(study):
    _run(_build(study))
    _build(study)
    assert variant_status(study, "z") == "current"
    _build(study, suffix="w")
    assert variant_status(study, "z") == "not_run"


def test_copy_mode_refreshes_copies_of_changed_primary_files(study):
    folder = _build(study, mode="copy")
    _run(folder)
    _edit_a(study)
    assert variant_status(study, "z") == "out_of_date"
    _build(study, mode="copy")
    assert (folder / "a.csv").read_bytes() == (study / "a.csv").read_bytes()
    _run(folder, refresh=True)
    assert variant_status(study, "z") == "current"


def test_list_and_all_variants_report_out_of_date(study, capsys):
    with pytest.raises(SystemExit):
        cli_main(["run", "--root", str(study), "--all-variants", "--yes"])
    capsys.readouterr()
    _edit_a(study)

    entries = {e["name"]: e for e in variant_statuses(study)}
    assert entries["z"]["status"] == "out_of_date"
    assert entries["z"]["changed"] == ["a.csv"]

    cli_main(["variants", "--root", str(study), "list"])
    out = capsys.readouterr().out
    assert "out of date" in out
    assert "changed: a.csv" in out

    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(study), "--all-variants", "--dry-run"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "Out of date: a.csv" in out
    assert "--refresh" in out

    with pytest.raises(SystemExit):
        cli_main(["run", "--root", str(study), "--all-variants", "--dry-run", "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert {v["name"]: v["status"] for v in data["variants"]} == {
        "z": "out_of_date", "y": "out_of_date",
    }

    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(study), "--all-variants", "--refresh", "--yes"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "Variant z is current" in out
    assert {e["status"] for e in variant_statuses(study)} == {"current"}


def test_a_stage_with_a_record_that_could_not_be_checked_is_not_current(study, monkeypatch):
    from referia.assess import pipeline_run
    from referia.assess.runner import RecordUpdates

    folder = _build(study)
    monkeypatch.setattr(
        pipeline_run, "update_every_record", lambda _reviewer: RecordUpdates(emptied={"r1": ["check"]})
    )
    result = _run(folder)
    assert [s.current for s in result.stages] == [False]
    assert variant_status(study, "z") != "current"
