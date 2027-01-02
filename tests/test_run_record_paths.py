"""``run.yml`` holds no full paths from the machine that made the run."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

from referia.assess.pipeline_run import RunPlan, StagePlan, execute_run, plan_run
from referia.assess.run_record import RunRecord, run_summary_path
from referia.assess.runner import PopulateBatchResult
from referia.assess.stage_checks import StageCheck
from referia.web import populate as web_populate, routes as web_routes

from test_cip002d_pipeline_run import _make_study, _summary
from test_cip002f_runner_write_guard import _primary, _variant


def _git_init(folder: Path) -> None:
    subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)


def _text(root: Path, run_id: str) -> str:
    return run_summary_path(root, run_id).read_text(encoding="utf-8")


def _data(root: Path, run_id: str) -> dict:
    return yaml.safe_load(_text(root, run_id))


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "homes" / "osuser"
    folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    return folder


# ---------------------------------------------------------------------------
# Fields
# ---------------------------------------------------------------------------

def test_command_run_records_relative_paths(tmp_path):
    repo = tmp_path / "repo"
    root = _make_study(repo / "studies" / "one")
    _git_init(repo)
    (repo / ".gitignore").write_text("_snapshots/\n", encoding="utf-8")
    for source in ("cli", "web"):
        execute_run(plan_run(root), run_id=f"r-{source}", entry_point=source)
        data = _data(root, f"r-{source}")
        assert data["study"]["root"] == "studies/one"
        assert [s["path"] for s in data["stages"]] == ["01_copy.md", "02_more.md"]
        assert str(tmp_path) not in _text(root, f"r-{source}")


def test_study_root_at_the_top_of_and_outside_a_repository(tmp_path):
    outside = RunRecord(tmp_path, "r-out", "command")
    assert outside.data["study"]["root"] is None
    _git_init(tmp_path)
    assert RunRecord(tmp_path, "r-top", "command").data["study"]["root"] == "."


def test_variant_run_records_relative_paths_that_still_work_in_a_copy(tmp_path):
    study = _primary(tmp_path / "study")
    folder = _variant(study, "z", {"suffix": "z"})
    assert execute_run(plan_run(folder), run_id="r-z").state == "completed"
    assert str(tmp_path) not in _text(folder, "r-z")

    copy = tmp_path / "elsewhere" / "copied"
    shutil.copytree(study, copy, symlinks=True)
    copied_folder = copy / folder.relative_to(study)
    data = _data(copied_folder, "r-z")
    assert (copied_folder / data["primary_root"]).resolve() == copy.resolve()
    (stage,) = data["stages"]
    # The stage file is a link to the primary's, and is recorded where it was opened.
    assert stage["path"] == "02_more.md"


def test_stage_path_through_a_linked_study_folder(tmp_path):
    root = _make_study(tmp_path / "study")
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    record = RunRecord(link, "r-1", "command")
    record.stage_started("a", link / "01_copy.md", write=False)
    record.stage_started("b", root / "sub" / ".." / "01_copy.md", write=False)
    assert [s["path"] for s in record.data["stages"]] == ["01_copy.md", "01_copy.md"]
    assert not any("outside_study" in s for s in record.data["stages"])


def test_stage_file_outside_the_study_is_recorded_by_name(tmp_path):
    record = RunRecord(tmp_path / "study", "r-1", "page")
    record.stage_started("x", tmp_path / "other" / "x.md", write=False)
    (stage,) = record.data["stages"]
    assert stage["path"] == "x.md" and stage["outside_study"] is True


def test_primary_that_does_not_hold_the_variant_is_not_recorded(tmp_path):
    record = RunRecord(tmp_path / "v", "r-1", "command")
    record.set_variant("z", tmp_path / "other")
    assert record.data["variant"] == "z" and record.data["primary_root"] is None


@pytest.mark.page_run_records
def test_page_run_records_relative_path(tmp_path, monkeypatch):
    monkeypatch.setattr(web_populate, "_candidate_study_roots", lambda *_a: [tmp_path])
    monkeypatch.setattr(web_populate, "_reviewer_config_file", lambda _r: tmp_path / "sub" / "p.yml")
    reviewer = MagicMock()
    reviewer._data = None
    run_id = web_routes._record_page_populate(MagicMock(), reviewer, "_f", ok=True)
    assert _data(tmp_path, run_id)["stages"][0]["path"] == "sub/p.yml"
    keys = web_routes._record_page_populate_all(
        MagicMock(), reviewer, "_f", {}, paused=False, n_ok=1, n_total=1, final=True
    )
    assert _data(tmp_path, keys["run_id"])["stages"][0]["path"] == "sub/p.yml"
    assert str(tmp_path) not in _text(tmp_path, run_id) + _text(tmp_path, keys["run_id"])


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

def test_run_error_does_not_hold_the_study_or_home_path(tmp_path, home):
    root = _make_study(tmp_path / "study")

    def _open(path):
        raise FileNotFoundError(f"no {root}/a.csv, {home}/lib/x.py or {home}")

    with pytest.raises(FileNotFoundError, match=str(root)):
        execute_run(plan_run(root), opener=_open, run_id="r-1", snapshot=False)
    assert _data(root, "r-1")["error"] == "FileNotFoundError: no a.csv, ~/lib/x.py or ~"
    assert str(tmp_path) not in _text(root, "r-1")


def test_row_and_check_errors_do_not_hold_the_study_path(tmp_path, monkeypatch):
    class _Reviewer:
        def resolve_execute_specs(self):
            return [{"field": "_a"}]

        def save_flows(self):
            pass

    def _run_all(_reviewer, field, _spec, **_kwargs):
        out = PopulateBatchResult(field=field, label=field, target="t", n_total=1, n_ok=0, n_fail=1)
        # The cut at 200 characters falls inside the study's path.
        out.failures = {"r1": OSError("x" * 180 + f" {tmp_path}/a.csv")}
        return out

    monkeypatch.setattr("referia.assess.pipeline_run.run_populate_all_rows", _run_all)

    def _unreadable(path):
        raise OSError(f"cannot read {path}")

    monkeypatch.setattr("referia.assess.stage_checks.read_check_store", _unreadable)
    stage = StagePlan(
        id="s1", path=str(tmp_path / "s1.md"), run=True, execute=["_a"],
        buttons=[_summary("_a", n_to_run=1)],
        checks=[StageCheck(name="n", store="a.csv", measure="rows")],
    )
    result = execute_run(
        RunPlan(root=tmp_path, stages=[stage]), opener=lambda _p: _Reviewer(), run_id="r-1"
    )
    assert result.state == "failed"
    (entry,) = _data(tmp_path, "r-1")["stages"]
    assert entry["buttons"][0]["errors"][0]["error"] == "OSError: " + "x" * 180 + " a.csv"
    assert entry["checks"][0]["problems"] == ["could not measure: cannot read a.csv"]
    assert str(tmp_path)[:20] not in _text(tmp_path, "r-1")


def test_shareable_text_replaces_only_whole_folders(tmp_path, home):
    study = home / "study"
    folder = study / "_variants" / "z"
    folder.mkdir(parents=True)
    record = RunRecord(folder, "r-1", "command")
    record.set_variant("z", study)
    clean = record.shareable_text
    assert clean(f"{folder}/b.csv") == "b.csv"
    assert clean(f"in {folder}.") == "in <study>."
    assert clean(f"'{study}/a.csv'") == "'<primary>/a.csv'"
    assert clean(f"{home}/study2/a.csv") == "~/study2/a.csv"
    assert clean(f"{home}2/a.csv") == f"{home}2/a.csv"
    assert clean("ordinary message, 1/2") == "ordinary message, 1/2"


def test_home_at_the_top_of_the_disk_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", "/")
    record = RunRecord(tmp_path, "r-1", "command")
    assert record.shareable_text("read /data/x.csv") == "read /data/x.csv"


# ---------------------------------------------------------------------------
# Earlier records
# ---------------------------------------------------------------------------

def test_earlier_record_is_read_and_left_alone(tmp_path):
    root = _make_study(tmp_path / "study")
    execute_run(plan_run(root), run_id="r-old")
    path = run_summary_path(root, "r-old")
    data = _data(root, "r-old")
    data["study"]["root"] = str(root)
    data["stages"][0]["path"] = str(root / "01_copy.md")
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    before = path.read_bytes()

    execute_run(plan_run(root, refresh=True), run_id="r-new")
    assert RunRecord.load(root, "r-old").data == data
    assert path.read_bytes() == before
