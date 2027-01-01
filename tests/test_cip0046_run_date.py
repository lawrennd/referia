"""``referia run`` gives every stage one date, and records it (CIP-0046)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.provenance import format_index_records, index_records
from referia.assess.run_record import RunRecord, run_summary_path, stage_run_dates
from referia.assess.runner import read_run_status
from referia.assess.variants import DEFAULT_VARIANTS_FILE, variant_freshness
from referia.cli import main as cli_main
from referia.util import dates

from test_cip002d_pipeline_run import _write_stage

DAY = date(2026, 10, 1)
NEXT = date(2026, 10, 2)


def _dated_stage(root: Path, name: str, source: dict, out: str, field: str, **extra) -> None:
    """A stage that writes the run date, read in the three ways that a flow can."""
    computed = {
        "field": field,
        "function": "render_liquid",
        "args": {"template": "{{ main }} {{ store }} {{ old }} {{ tag }}"},
        "row_args": {"main": "run_date", "store": f"{field}_store", "old": f"{field}_old",
                     "tag": "tag"},
        "refresh": True,
    }
    params = root / "_data" / name / "parameters.yml"
    params.parent.mkdir(parents=True, exist_ok=True)
    params.write_text(yaml.safe_dump([{"index": "p", "tag": "-", **extra}]), encoding="utf-8")
    _write_stage(root, name, {
        "parameters": {"type": "yaml", "directory": f"_data/{name}", "filename": params.name,
                       "index": "index", "select": "p"},
        "input": {**source, "index": "id", "compute": [
            {"field": f"{field}_store", "function": "render_liquid",
             "args": {"template": "{{ d }}", "d": "{{ run_date }}"}},
            {"field": f"{field}_old", "function": "today"},
        ]},
        "output": {"type": "csv", "filename": out, "index": "id", "columns": [field]},
        "review": [
            {"type": "Textarea", "field": field},
            {"type": "PopulateButton", "field": f"_{field}",
             "args": {"target": field, "description": field, "compute": computed}},
        ],
        "execute": [f"_{field}"],
    })


@pytest.fixture
def study(tmp_path) -> Path:
    root = tmp_path / "study"
    root.mkdir()
    (root / "items.json").write_text(json.dumps([{"id": "r1"}, {"id": "r2"}]), encoding="utf-8")
    _dated_stage(root, "01_one", {"type": "json", "filename": "items.json"}, "a.csv", "one")
    _dated_stage(root, "02_two", {"type": "csv", "filename": "a.csv"}, "b.csv", "two")
    return root


@pytest.fixture
def clock(monkeypatch):
    """Move to the next day each time that the date is read."""
    days = iter([DAY, NEXT, date(2026, 10, 3), date(2026, 10, 4)])
    monkeypatch.setattr(dates, "utc_today", lambda: next(days))


def _run(root, *args):
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(root), *args])
    return exc.value.code


def _summaries(root: Path) -> list[dict]:
    return [yaml.safe_load(p.read_text()) for p in sorted(root.glob("_runs/*/run.yml"))]


def _written(path: Path, day: date) -> None:
    text = path.read_text()
    assert text.count(f"{day} {day} {day} ") == 2, text


def test_the_date_is_in_utc(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            # 00:30 on 2 July in London, which is still 1 July in UTC.
            return datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(dates, "datetime", Clock)
    assert dates.utc_today() == date(2026, 7, 1)


@pytest.mark.parametrize("text", ["20261001", "2026-10-1", "2026-02-30", "2026-W40-4", "today", ""])
def test_only_full_dates_are_accepted(text, study, capsys):
    with pytest.raises(ValueError):
        dates.parse_iso_date(text)
    assert _run(study, f"--run-date={text}") == 2
    assert "--run-date" in capsys.readouterr().err
    # Refused before the lock is taken or anything is written.
    assert read_run_status(study) is None
    assert not (study / "_runs").exists()


def test_a_run_has_one_date_even_past_midnight(study, clock):
    assert _run(study) == 0
    _written(study / "a.csv", DAY)
    _written(study / "b.csv", DAY)
    (summary,) = _summaries(study)
    assert summary["run_date"] == "2026-10-01"
    assert list(summary)[list(summary).index("started_at") + 1] == "run_date"
    assert all("run_date" not in s for s in summary["stages"])


def test_a_plan_keeps_its_date_until_it_runs(study, clock):
    plan = plan_run(study)
    assert plan.run_date == DAY
    assert execute_run(plan).ok
    _written(study / "b.csv", DAY)


def test_run_date_repeats_an_earlier_run(study, clock):
    assert _run(study, "--run-date", "2025-03-04") == 0
    _written(study / "b.csv", date(2025, 3, 4))
    (summary,) = _summaries(study)
    assert summary["run_date"] == "2025-03-04"
    # The time it happened is still the time it happened.
    assert not summary["started_at"].startswith("2025-03-04")


def test_a_run_button_has_a_date_too(study, clock):
    """It starts this command (``run_routes._run_command``)."""
    assert _run(study, "--yes", "--entry-point", "web", "--run-id", "r-web") == 0
    (summary,) = _summaries(study)
    assert (summary["source"], summary["run_date"]) == ("RunButton", "2026-10-01")


def test_dry_run_shows_the_date(study, clock, capsys):
    assert _run(study, "--dry-run") == 0
    assert "Run date: 2026-10-01\n" in capsys.readouterr().out
    assert _run(study, "--dry-run", "--format", "json", "--run-date", "2025-03-04") == 0
    assert json.loads(capsys.readouterr().out)["run_date"] == "2025-03-04"


@pytest.mark.parametrize("own", ["2024-05-06", "2026-10-01"])
def test_a_stage_with_its_own_date_keeps_and_records_it(study, clock, own):
    """Also when it happens to be the run's: a later run would not change it."""
    _dated_stage(study, "02_two", {"type": "csv", "filename": "a.csv"}, "b.csv", "two", run_date=own)
    assert _run(study) == 0
    _written(study / "a.csv", DAY)
    # In a store, ``today`` still gives the run's date: lynguine has a task for that.
    assert (study / "b.csv").read_text().count(f",{own} {own} ") == 2
    (summary,) = _summaries(study)
    assert summary["run_date"] == "2026-10-01"
    first, second = summary["stages"]
    assert "run_date" not in first
    assert second["run_date"] == own
    assert stage_run_dates(study, "02_two", [summary["run_id"]]) == {summary["run_id"]: own}
    (row,) = index_records(study, "02_two", "r1")
    assert row["run_date"] == own


def test_variants_share_the_date_and_a_new_day_leaves_them_current(study, monkeypatch, clock):
    path = study / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True)
    path.write_text(yaml.safe_dump([
        {"name": n, "set": {"02_two": {"tag": n}}} for n in ("y", "z")
    ]))
    assert _run(study) == 0  # the primary, on the first day
    assert _run(study, "--all-variants", "--refresh") == 0
    for name in ("y", "z"):
        folder = study / "_variants" / name
        _written(folder / "b.csv", NEXT)
        assert [s["run_date"] for s in _summaries(folder)] == ["2026-10-02"]
        monkeypatch.setattr(dates, "utc_today", lambda: date(2027, 1, 1))
        fresh = variant_freshness(folder)
        assert (fresh["status"], fresh["changed"]) == ("current", [])


def test_a_reload_keeps_the_date(study):
    from referia.assess.pipeline_run import open_stage_reviewer

    reviewer = open_stage_reviewer(study / "01_one.md", study, run_date=DAY)
    reviewer.load_flows(reload=True)
    assert reviewer._data.compute.run_date == DAY


def test_provenance_shows_the_date_or_that_it_was_not_recorded(study, clock):
    assert _run(study) == 0
    (row,) = index_records(study, "01_one", "r1")
    assert row["run_date"] == "2026-10-01"
    assert "  run_date: 2026-10-01" in format_index_records("r1", [row])

    # A record made before this has no date, and it is not guessed from started_at.
    path = run_summary_path(study, row["run_id"])
    summary = yaml.safe_load(path.read_text())
    del summary["run_date"]
    path.write_text(yaml.safe_dump(summary, sort_keys=False))
    assert RunRecord.load(study, row["run_id"]).state == "completed"
    (row,) = index_records(study, "01_one", "r1")
    assert row["run_date"] is None
    assert "  run_date: not recorded" in format_index_records("r1", [row])


def test_run_dates_leave_out_missing_runs(study):
    assert stage_run_dates(study, "01_one", ["gone", ""]) == {}


def test_a_stage_writes_its_own_date_at_once(tmp_path):
    from types import SimpleNamespace as NS

    record = RunRecord.start(tmp_path, "command", "r-1", run_date=NEXT)
    record.stage_run_date("s", NS(_data=NS(compute=NS(flow_run_date=DAY))))
    assert stage_run_dates(tmp_path, "s", ["r-1"]) == {"r-1": "2026-10-01"}
    assert stage_run_dates(tmp_path, "other", ["r-1"]) == {"r-1": "2026-10-02"}
