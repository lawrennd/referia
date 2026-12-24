"""Tests for CIP-0030 Part 2: snapshots and ``referia snapshot``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import yaml

from referia.assess import snapshots as snapmod
from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.row_records import stage_records_path
from referia.assess.runner import RunAlreadyActiveError, acquire_run_lock
from referia.assess.snapshots import (
    KEEP_AUTOMATIC,
    SnapshotError,
    create_snapshot,
    diff_snapshot,
    list_snapshots,
    prune_snapshots,
    read_snapshot,
    restore_snapshot,
    snapshot_stage_files,
    snapshot_stages,
    snapshots_dir,
)
from referia.cli import main as cli_main

from test_cip002d_pipeline_run import _make_study


def _set_template(stage: Path, template: str) -> None:
    text = stage.read_text(encoding="utf-8")
    stage.write_text(text.replace("'{{ x }}-c'", f"'{template}'"), encoding="utf-8")


def _add_to_frontmatter(stage: Path, block: str) -> None:
    text = stage.read_text(encoding="utf-8")
    head, sep, rest = text.partition("\n---")
    stage.write_text(head + "\n" + block.rstrip("\n") + sep + rest, encoding="utf-8")


@pytest.fixture
def study(tmp_path):
    """A two-stage study that has run once, so both stages have output."""
    root = _make_study(tmp_path / "study")
    assert execute_run(plan_run(root), run_id="r-1").state == "completed"
    return root


# ---------------------------------------------------------------------------
# Automatic snapshots before a run
# ---------------------------------------------------------------------------

def test_first_run_has_nothing_to_snapshot(tmp_path):
    root = _make_study(tmp_path / "study")
    result = execute_run(plan_run(root), run_id="r-1")
    assert result.snapshot is None
    assert list_snapshots(root) == []


def test_run_snapshots_only_stages_about_to_run(study):
    result = execute_run(plan_run(study, only="02_more", refresh=True), run_id="r-2")
    snap = read_snapshot(study, result.snapshot)
    assert snap["kind"] == "automatic"
    assert snap["reason"] == "before-refresh"
    assert snap["run_id"] == "r-2"
    assert result.snapshot.endswith("-before-refresh")
    assert snap["stages"] == ["02_more"]
    paths = {f["path"] for f in snap["files"]}
    assert paths == {"02_more.md", "b.csv", "_runs/records/02_more.parquet"}
    run_yml = study / "_runs" / "r-2" / "run.yml"
    if run_yml.exists():
        assert yaml.safe_load(run_yml.read_text())["snapshot"] == result.snapshot


def test_snapshot_holds_the_store_before_the_run(study):
    before = (study / "a.csv").read_bytes()
    _set_template(study / "01_copy.md", "{{ x }}-d")
    result = execute_run(plan_run(study, only="01_copy", refresh=True), run_id="r-2")
    assert (study / "a.csv").read_bytes() != before
    assert (snapshots_dir(study) / result.snapshot / "a.csv").read_bytes() == before


def test_plain_run_reason_is_before_run(study):
    result = execute_run(plan_run(study, only="01_copy"), run_id="r-2")
    assert result.snapshot.endswith("-before-run")


def test_no_snapshot_skips_the_step(study):
    result = execute_run(plan_run(study), run_id="r-2", snapshot=False)
    assert result.snapshot is None
    assert not snapshots_dir(study).exists()


def test_identical_files_are_listed_but_not_copied_again(study):
    first = execute_run(plan_run(study, only="01_copy"), run_id="r-2").snapshot
    second = execute_run(plan_run(study, only="01_copy"), run_id="r-3").snapshot
    snap = read_snapshot(study, second)
    by_path = {f["path"]: f for f in snap["files"]}
    # The stage file is unchanged between the runs, so it is stored once.
    assert by_path["01_copy.md"]["stored_in"] == first
    assert not (snapshots_dir(study) / second / "01_copy.md").exists()
    assert (snapshots_dir(study) / first / "01_copy.md").exists()


def test_identical_content_at_another_path_points_at_the_stored_copy(study):
    data = (study / "a.csv").read_bytes()
    first = create_snapshot(study, {"01_copy": {"files": ["a.csv"]}}, name="one")
    (study / "copy.csv").write_bytes(data)
    second = create_snapshot(study, {"x": {"files": ["copy.csv"]}}, name="two")
    (entry,) = read_snapshot(study, second.name)["files"]
    assert entry["stored_in"] == first.name and entry["stored_path"] == "a.csv"
    assert second.n_copied == 0
    (study / "copy.csv").write_text("changed")
    restore_snapshot(study, "two", snapshot_first=False)
    assert (study / "copy.csv").read_bytes() == data


def test_snapshot_is_a_real_copy_not_a_link(study):
    made = create_snapshot(study, snapshot_stages(study, ["01_copy"]), name="keep")
    held = snapshots_dir(study) / made.name / "a.csv"
    original = held.read_bytes()
    assert held.stat().st_ino != (study / "a.csv").stat().st_ino
    # Written in place, as a store is, the snapshot must not change.
    with (study / "a.csv").open("r+b") as fh:
        fh.write(b"XXXX")
    assert held.read_bytes() == original


def test_caches_are_left_out_unless_the_stage_asks(study):
    cache = study / "_cache"
    cache.mkdir()
    (cache / "emb.parquet").write_bytes(b"cache")
    meta = {"output": {"filename": "a.csv"}}
    files = snapshot_stage_files(study, "01_copy", study / "01_copy.md", meta)["files"]
    assert not any(f.startswith("_cache") for f in files)

    _add_to_frontmatter(study / "01_copy.md", "snapshot:\n  include:\n  - _cache\n  - gone.parquet")
    spec = snapshot_stages(study, ["01_copy"])["01_copy"]
    assert "_cache/emb.parquet" in spec["files"]
    assert "gone.parquet" in spec["missing"]


def test_include_may_be_a_single_path(study):
    (study / "extra.txt").write_text("x")
    meta = {"output": {"filename": "a.csv"}, "snapshot": {"include": "extra.txt"}}
    assert "extra.txt" in snapshot_stage_files(study, "01_copy", study / "01_copy.md", meta)["files"]
    meta["snapshot"] = {"include": 3}
    assert "extra.txt" not in snapshot_stage_files(study, "01_copy", study / "01_copy.md", meta)["files"]


def test_directory_stores_outside_paths_and_absent_records(study, caplog):
    (study / "packdir").mkdir()
    (study / "packdir" / "p1.json").write_text("{}")
    meta = {
        "output": [{"filename": "a.csv"}, {"filename": "../outside.csv"}],
        "pack": {"directory": "packdir", "filename": "p1.json"},
    }
    (study.parent / "outside.csv").write_text("id\n")
    spec = snapshot_stage_files(study, "new_stage", study / "01_copy.md", meta)
    assert "packdir/p1.json" in spec["files"]
    assert not any("outside" in f for f in spec["files"])
    assert "outside the study root" in caplog.text
    assert "_runs/records/new_stage.parquet" in spec["missing"]

    meta = {"output": {"directory": "packdir", "filename": "."}}
    walked = snapshot_stage_files(study, "01_copy", study / "01_copy.md", meta)["files"]
    assert "packdir/p1.json" in walked


def test_stage_without_output_has_nothing_to_snapshot(tmp_path):
    root = _make_study(tmp_path / "study")
    meta = {"output": {"filename": "a.csv"}}
    assert snapshot_stage_files(root, "01_copy", root / "01_copy.md", meta) == {"files": [], "missing": []}
    assert snapshot_stage_files(root, "01_copy", root / "01_copy.md", {"output": {"filename": "_snapshots"}}) == {
        "files": [], "missing": []
    }


def test_create_with_nothing_returns_none(study):
    assert create_snapshot(study, {}) is None
    assert create_snapshot(study, {"s": {"files": []}}) is None


def test_files_gone_before_copy_are_skipped(study):
    made = create_snapshot(study, {"01_copy": {"files": ["a.csv", "vanished.csv"]}}, name="n")
    assert [f["path"] for f in read_snapshot(study, made.name)["files"]] == ["a.csv"]


# ---------------------------------------------------------------------------
# Disk space and git
# ---------------------------------------------------------------------------

def test_not_enough_disk_stops_the_run_before_any_change(study, monkeypatch):
    before = (study / "a.csv").read_bytes()
    monkeypatch.setattr(
        snapmod.shutil, "disk_usage", lambda _p: SimpleNamespace(total=10, used=10, free=1)
    )
    _set_template(study / "01_copy.md", "{{ x }}-d")
    with pytest.raises(SnapshotError, match="not enough disk space"):
        execute_run(plan_run(study, only="01_copy", refresh=True), run_id="r-2")
    assert (study / "a.csv").read_bytes() == before
    assert not any(p.name.endswith(".partial") for p in snapshots_dir(study).iterdir())
    # The lock is released, so a run without a snapshot goes ahead.
    result = execute_run(plan_run(study, only="01_copy", refresh=True), run_id="r-3", snapshot=False)
    assert result.state == "completed"


def test_failed_copy_leaves_no_partial_folder(study, monkeypatch):
    def _boom(*_a, **_k):
        raise OSError("disk went away")

    monkeypatch.setattr(snapmod.shutil, "copy2", _boom)
    with pytest.raises(OSError):
        create_snapshot(study, snapshot_stages(study), name="n")
    assert list(snapshots_dir(study).iterdir()) == []


def test_stale_partial_folder_is_replaced(study, monkeypatch):
    monkeypatch.setattr(snapmod, "_new_name", lambda *_a: "fixed")
    (snapshots_dir(study) / "fixed.partial").mkdir(parents=True)
    made = create_snapshot(study, snapshot_stages(study))
    assert made.name == "fixed" and (made.path / "snapshot.yml").is_file()


def _git_init(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)


def test_refused_in_git_repo_that_does_not_ignore_snapshots(study):
    _git_init(study)
    with pytest.raises(SnapshotError, match="not ignored by git"):
        create_snapshot(study, snapshot_stages(study), name="n")
    with pytest.raises(SnapshotError, match="--no-snapshot"):
        execute_run(plan_run(study), run_id="r-2")
    (study / ".gitignore").write_text("_snapshots/\n")
    assert create_snapshot(study, snapshot_stages(study), name="n") is not None


def test_git_missing_is_not_a_refusal(study, monkeypatch):
    def _no_git(*_a, **_k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(snapmod.subprocess, "run", _no_git)
    assert create_snapshot(study, snapshot_stages(study), name="n") is not None


# ---------------------------------------------------------------------------
# Names, listing and pruning
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["", "_x", ".x", "a/b", "a b"])
def test_bad_names_are_refused(study, bad):
    with pytest.raises(SnapshotError, match="must start with"):
        create_snapshot(study, snapshot_stages(study), name=bad)


def test_duplicate_name_is_refused(study):
    create_snapshot(study, snapshot_stages(study), name="n")
    with pytest.raises(SnapshotError, match="already exists"):
        create_snapshot(study, snapshot_stages(study), name="n")


def test_automatic_names_do_not_collide(study, monkeypatch):
    names = {create_snapshot(study, snapshot_stages(study), reason="before run!").name for _ in range(3)}
    assert len(names) == 3
    assert all("-before-run" in n for n in names)
    assert snapmod._reason_slug("!!!") == "snapshot"


def test_read_unknown_and_unreadable_snapshots(study, caplog):
    with pytest.raises(SnapshotError, match="no snapshot named"):
        read_snapshot(study, "nope")
    bad = snapshots_dir(study) / "bad"
    bad.mkdir(parents=True)
    (bad / "snapshot.yml").write_text("- a list\n")
    (snapshots_dir(study) / "empty").mkdir()
    assert list_snapshots(study) == []
    assert "unreadable snapshot" in caplog.text


def test_newest_five_automatic_kept_and_named_never_pruned(study):
    named = create_snapshot(study, snapshot_stages(study), name="keep-me")
    made = []
    for i in range(KEEP_AUTOMATIC + 2):
        (study / "b.csv").write_text(f"id,more\nr1,{i}\n")
        made.append(create_snapshot(study, snapshot_stages(study), reason="before-run").name)
    snaps = list_snapshots(study)
    assert named.name in [s["name"] for s in snaps]
    automatic = [s for s in snaps if s["kind"] == "automatic"]
    assert len(automatic) == KEEP_AUTOMATIC
    assert automatic[-1]["name"] == made[-1]
    # The oldest kept automatic snapshot holds the third version of b.csv.
    held = {f["path"]: f for f in automatic[0]["files"]}["b.csv"]
    assert snapmod._stored_file(snapshots_dir(study), held).read_text() == "id,more\nr1,2\n"


def test_pruning_moves_files_other_snapshots_still_use(study):
    first = create_snapshot(study, snapshot_stages(study), reason="before-run", prune=False).name
    second = create_snapshot(study, snapshot_stages(study), reason="before-run", prune=False).name
    assert all(f["stored_in"] == first for f in read_snapshot(study, second)["files"])
    assert prune_snapshots(study, keep_automatic=1) == [first]
    snap = read_snapshot(study, second)
    assert all(f["stored_in"] == second and "stored_path" not in f for f in snap["files"])
    restore_snapshot(study, second, snapshot_first=False)


def test_pruning_records_a_different_path_for_the_heir(study):
    data = (study / "a.csv").read_bytes()
    first = create_snapshot(study, {"s": {"files": ["a.csv"]}}, reason="r", prune=False).name
    (study / "copy.csv").write_bytes(data)
    second = create_snapshot(study, {"s": {"files": ["copy.csv", "a.csv"]}}, reason="r", prune=False).name
    prune_snapshots(study, keep_automatic=1)
    files = {f["path"]: f for f in read_snapshot(study, second)["files"]}
    # The file moves to the heir at the first entry's path; the other entry points at it.
    assert "stored_path" not in files["copy.csv"]
    assert files["a.csv"]["stored_path"] == "copy.csv"
    (study / "a.csv").write_text("x")
    restore_snapshot(study, second, snapshot_first=False)
    assert (study / "a.csv").read_bytes() == data


def test_pruning_leaves_unshared_files(study):
    create_snapshot(study, {"s": {"files": ["a.csv"]}}, reason="r", prune=False)
    (study / "a.csv").write_text("new")
    create_snapshot(study, {"s": {"files": ["a.csv"]}}, reason="r", prune=False)
    assert len(prune_snapshots(study, keep_automatic=1)) == 1
    assert len(list_snapshots(study)) == 1


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------

def test_restore_gives_byte_identical_stores(study):
    files = ["a.csv", "b.csv", "01_copy.md", "02_more.md"]
    original = {f: (study / f).read_bytes() for f in files}
    create_snapshot(study, snapshot_stages(study), name="good")
    _set_template(study / "01_copy.md", "{{ x }}-d")
    execute_run(plan_run(study, refresh=True), run_id="r-2", snapshot=False)
    assert (study / "a.csv").read_bytes() != original["a.csv"]
    out = restore_snapshot(study, "good")
    assert {f: (study / f).read_bytes() for f in files} == original
    assert out["before"] and out["before"].endswith("before-restore-good")
    # The state before the restore is kept, and can itself be restored.
    restore_snapshot(study, out["before"], snapshot_first=False)
    assert (study / "a.csv").read_bytes() != original["a.csv"]


def test_restore_removes_files_that_were_missing(study):
    meta = {"output": [{"filename": "a.csv"}, {"filename": "later.csv"}]}
    spec = snapshot_stage_files(study, "01_copy", study / "01_copy.md", meta)
    create_snapshot(study, {"01_copy": spec}, name="n")
    (study / "later.csv").write_text("id\n")
    (study / "later_dir").mkdir()
    snap_yml = snapshots_dir(study) / "n" / "snapshot.yml"
    data = yaml.safe_load(snap_yml.read_text())
    data["missing"].append({"path": "later_dir", "stage": "01_copy"})
    snap_yml.write_text(yaml.safe_dump(data))
    out = restore_snapshot(study, "n")
    assert sorted(out["removed"]) == ["later.csv", "later_dir"]
    assert not (study / "later.csv").exists() and not (study / "later_dir").exists()


def test_restore_takes_the_run_lock(study):
    create_snapshot(study, snapshot_stages(study), name="n")
    lock = acquire_run_lock(study, entry_point="cli")
    try:
        with pytest.raises(RunAlreadyActiveError):
            restore_snapshot(study, "n")
    finally:
        lock.release(state="completed")


def test_restore_refuses_an_incomplete_snapshot(study):
    made = create_snapshot(study, snapshot_stages(study), name="n")
    (made.path / "a.csv").unlink()
    with pytest.raises(SnapshotError, match="incomplete"):
        restore_snapshot(study, "n")


def test_restore_checks_hashes_and_releases_the_lock(study):
    made = create_snapshot(study, snapshot_stages(study), name="n")
    (made.path / "a.csv").write_text("tampered")
    current = (study / "a.csv").read_bytes()
    with pytest.raises(SnapshotError, match="does not match its hash"):
        restore_snapshot(study, "n", snapshot_first=False)
    assert (study / "a.csv").read_bytes() == current
    assert not (study / "a.csv.restore-tmp").exists()
    lock = acquire_run_lock(study, entry_point="cli")
    lock.release(state="completed")


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

def test_diff_compares_rows_parameters_and_checks(study):
    _add_to_frontmatter(
        study / "01_copy.md",
        "checks:\n- name: rows\n  store: a.csv\n  measure: rows\n  expect: 2\n"
        "- name: absent\n  store: nope.csv\n  measure: rows\n  min: 0\n",
    )
    create_snapshot(study, snapshot_stages(study), name="n")
    df = pd.read_csv(study / "a.csv")
    pd.concat([df, df.assign(id=["r3", "r4"])]).to_csv(study / "a.csv", index=False)
    _set_template(study / "01_copy.md", "{{ x }}-d")
    diff = diff_snapshot(study, "n")
    stage = next(s for s in diff["stages"] if s["id"] == "01_copy")
    files = {f["path"]: f for f in stage["files"]}
    assert files["a.csv"]["status"] == "changed"
    assert (files["a.csv"]["rows_then"], files["a.csv"]["rows_now"]) == (2, 4)
    assert files["01_copy.md"]["status"] == "changed"
    (param,) = stage["parameters"]
    assert param["then"] == "{{ x }}-c" and param["now"] == "{{ x }}-d"
    checks = {c["name"]: c for c in stage["checks"]}
    assert (checks["rows"]["then"], checks["rows"]["now"]) == (2, 4)
    assert "then_error" in checks["absent"] and "now_error" in checks["absent"]
    other = next(s for s in diff["stages"] if s["id"] == "02_more")
    assert {f["status"] for f in other["files"]} == {"unchanged"}


def test_diff_reports_missing_files_and_bad_checks(study):
    create_snapshot(study, snapshot_stages(study, ["02_more"]), name="n")
    (study / "b.csv").unlink()
    stage = study / "02_more.md"
    _add_to_frontmatter(stage, "checks: 3")
    (out,) = diff_snapshot(study, "n")["stages"]
    files = {f["path"]: f for f in out["files"]}
    assert files["b.csv"]["status"] == "missing now" and files["b.csv"]["rows_now"] is None
    assert out["checks"][0]["name"] is None
    stage.unlink()
    (out,) = diff_snapshot(study, "n")["stages"]
    files = {f["path"]: f for f in out["files"]}
    assert files["02_more.md"]["status"] == "missing now"
    assert out["parameters"]  # every key is gone now


def test_diff_tolerates_unreadable_files(study):
    (study / "notes.md").write_text("---\n: [unclosed\n---\n")
    (study / "blob.bin").write_bytes(b"\x00\x01")
    create_snapshot(study, {"x": {"files": ["notes.md", "blob.bin"]}}, name="n")
    (out,) = diff_snapshot(study, "n")["stages"]
    files = {f["path"]: f for f in out["files"]}
    assert files["blob.bin"]["rows_then"] is None and files["blob.bin"]["rows_now"] is None
    assert out["parameters"] == []


def test_diff_check_on_store_outside_the_snapshot(study):
    _add_to_frontmatter(study / "02_more.md", "checks:\n- name: up\n  store: a.csv\n  measure: rows\n  min: 0\n")
    create_snapshot(study, {"02_more": {"files": ["02_more.md"]}}, name="n")
    (out,) = diff_snapshot(study, "n")["stages"]
    (check,) = out["checks"]
    assert check["now"] == 2 and check["then_error"] == "store not in snapshot"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main_no_exit(argv):
    try:
        cli_main(argv)
    except SystemExit as exc:
        return exc.code or 0
    return 0


def test_cli_create_list_diff_restore(study, capsys):
    assert _main_no_exit(["snapshot", "--root", str(study), "create", "first"]) == 0
    assert "first" in capsys.readouterr().out
    assert _main_no_exit(["snapshot", "--root", str(study), "list"]) == 0
    out = capsys.readouterr().out
    assert "first" in out and "named" in out
    (study / "a.csv").write_text("id,copied\nr1,z\n")
    assert _main_no_exit(["snapshot", "--root", str(study), "diff", "first"]) == 0
    assert "a.csv: changed  rows 2 -> 1" in capsys.readouterr().out
    assert _main_no_exit(["snapshot", "--root", str(study), "restore", "first"]) == 0
    out = capsys.readouterr().out
    assert "Current state saved as" in out and "Restored" in out
    assert pd.read_csv(study / "a.csv").shape[0] == 2


def test_cli_json_output(study, capsys):
    assert _main_no_exit(["snapshot", "--root", str(study), "--format", "json", "create", "n", "--to", "01_copy"]) == 0
    made = json.loads(capsys.readouterr().out)
    assert made["name"] == "n" and made["files"] == 3
    assert read_snapshot(study, "n")["stages"] == ["01_copy"]
    _main_no_exit(["snapshot", "--root", str(study), "--format", "json", "list"])
    (item,) = json.loads(capsys.readouterr().out)
    assert item["name"] == "n" and item["files"] == 3
    _main_no_exit(["snapshot", "--root", str(study), "--format", "json", "diff", "n"])
    assert json.loads(capsys.readouterr().out)["name"] == "n"
    _main_no_exit(["snapshot", "--root", str(study), "--format", "json", "restore", "n"])
    assert json.loads(capsys.readouterr().out)["name"] == "n"


def test_cli_diff_text_shows_parameters_and_check_errors(study, capsys):
    _add_to_frontmatter(study / "01_copy.md", "checks:\n- name: absent\n  store: nope.csv\n  measure: rows\n  min: 0\n")
    _main_no_exit(["snapshot", "--root", str(study), "create", "n"])
    _set_template(study / "01_copy.md", "{{ x }}-d")
    _add_to_frontmatter(study / "02_more.md", "checks: 3")
    capsys.readouterr()
    _main_no_exit(["snapshot", "--root", str(study), "diff", "n"])
    out = capsys.readouterr().out
    assert "args.template: '{{ x }}-c' -> '{{ x }}-d'" in out
    assert "check absent: None -> None (then:" in out
    assert "checks: checks must be a list" in out


def test_cli_errors(study, tmp_path, capsys):
    assert _main_no_exit(["snapshot", "--root", str(study), "diff", "nope"]) == 2
    assert "no snapshot named" in capsys.readouterr().err
    empty = _make_study(tmp_path / "empty")
    assert _main_no_exit(["snapshot", "--root", str(empty), "create", "n"]) == 1
    assert "no stage has saved output" in capsys.readouterr().err
    assert _main_no_exit(["snapshot", "--root", str(study), "list"]) == 0
    assert "No snapshots." in capsys.readouterr().out
    lock = acquire_run_lock(study, entry_point="cli")
    try:
        assert _main_no_exit(["snapshot", "--root", str(study), "create", "n"]) == 2
    finally:
        lock.release(state="completed")
    _git_init(study)
    assert _main_no_exit(["snapshot", "--root", str(study), "create", "n"]) == 2
    assert "not ignored by git" in capsys.readouterr().err


def test_cli_without_action_prints_help(study, capsys):
    assert _main_no_exit(["snapshot", "--root", str(study)]) == 0
    assert "create" in capsys.readouterr().out


def test_cli_run_no_snapshot_and_report(study, capsys):
    assert _main_no_exit(["run", "--root", str(study), "--only", "01_copy", "--no-snapshot"]) == 0
    assert "Snapshot " not in capsys.readouterr().out
    assert not snapshots_dir(study).exists()
    assert _main_no_exit(["run", "--root", str(study), "--only", "01_copy"]) == 0
    assert "Snapshot " in capsys.readouterr().out
    assert _main_no_exit(["run", "--root", str(study), "--only", "01_copy", "--format", "json"]) == 0
    assert "-before-run" in json.loads(capsys.readouterr().out)["snapshot"]


def test_cli_run_snapshot_refusal_is_an_error(study, capsys):
    _git_init(study)
    assert _main_no_exit(["run", "--root", str(study), "--only", "01_copy"]) == 2
    assert "not ignored by git" in capsys.readouterr().err


def test_records_file_path_matches_snapshot_path(study):
    rel = stage_records_path(study, "01_copy").relative_to(study.resolve()).as_posix()
    assert rel in snapshot_stages(study)["01_copy"]["files"]
