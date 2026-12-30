"""CIP-0045 step 2: the state of every branch and stage, and ``referia status``.

``01_copy`` feeds ``02_more`` (``suffix``), which feeds ``03_next`` (``tail``).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.pipeline_state import (
    STATE_LABELS,
    FileCache,
    pipeline_progress,
    pipeline_state,
)
from referia.assess.run_record import RunRecord
from referia.assess.runner import acquire_run_lock
from referia.assess.variants import VariantError, prepare_variants, read_variant_manifest
from referia.cli import main as cli_main

from test_cip002d_pipeline_run import _write_stage
from test_cip002f_inherited_inputs import _inherit_input
from test_cip002f_two_owned_stages import _template  # noqa: F401  (fixture)
from test_cip0045_reused_results import (
    _by_hand,
    _declare,
    _declared,
    _edit,
    _edit_config,
    _entry,
    _rerun_source,
)

STAGES = ["01_copy", "02_more", "03_next"]


@pytest.fixture
def study(_template, tmp_path) -> Path:  # noqa: F811
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _cells(study: Path, branch: str, **kw) -> dict[str, dict]:
    state = pipeline_state(study, **kw)
    return next(b for b in state["branches"] if b["name"] == branch)["cells"]


def _states(study: Path, branch: str, **kw) -> list[str]:
    cells = _cells(study, branch, **kw)
    return [cells[sid]["state"] for sid in STAGES]


def _run(folder: Path, **kw) -> str:
    result = execute_run(plan_run(folder, count_rows=False, **kw), snapshot=False)
    assert result.state == "completed", result.error
    return result.run_id


def _built(study: Path, *entries: dict) -> Path:
    _declare(study, *(entries or (_entry("z", "z"),)))
    return prepare_variants(study)[0]


def _set_manifest(folder: Path, change) -> None:
    manifest = read_variant_manifest(folder)
    change(manifest)
    (folder / "variant.yml").write_text(yaml.safe_dump(manifest), encoding="utf-8")


def _record(root: Path, stage: str, *, state="completed", source="command", saved=True, **entry):
    """Write the record of a run of *stage* that started after every other one."""
    record = RunRecord(root, f"run-{stage}-{state}-{source}", source)
    record.data["started_at"] = "2099-01-01T00:00:00Z"
    record.stage_started(stage, write=False)
    record._stage(stage).update(entry, saved=saved)
    if state == "running":
        record.write()
    else:
        record.finish(state, "the reason" if state == "failed" else None)
    return record


def _dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    return child.pid


def _tree(root: Path) -> dict[str, tuple]:
    out = {}
    for where, dirs, files in os.walk(root):
        for name in dirs + files:
            path = Path(where) / name
            if path.is_symlink():
                out[str(path)] = ("link", os.readlink(path))
            elif path.is_file():
                out[str(path)] = (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                out[str(path)] = ("dir",)
    return out


# --- The primary run ---


def test_a_study_without_variants(study):
    state = pipeline_state(study)
    assert [s["id"] for s in state["stages"]] == STAGES
    assert {"from": "01_copy", "to": "02_more"} in state["edges"]
    assert [(b["name"], b["primary"]) for b in state["branches"]] == [("primary", True)]
    assert state["runs"] == [] and state["problems"] == []
    json.dumps(state)


def test_the_primary_is_saved_with_a_date_and_never_current(study):
    cells = _cells(study, "primary")
    assert {c["state"] for c in cells.values()} == {"saved"}
    assert all(c["saved_at"] for c in cells.values())
    _run(study, refresh=True)
    assert _states(study, "primary") == ["saved"] * 3


def test_a_missing_result_is_not_run(study):
    (study / "c.csv").unlink()
    assert _states(study, "primary") == ["saved", "saved", "not_run"]


def test_a_result_without_a_run_record_is_dated_by_its_file(study):
    shutil.rmtree(study / "_runs")
    os.utime(study / "a.csv", (1_000_000_000, 1_000_000_000))
    cell = _cells(study, "primary")["01_copy"]
    assert (cell["state"], cell["saved_at"], cell["last_run"]) == (
        "saved", "2001-09-09T01:46:40Z", None)


def test_a_stage_only_ever_run_from_its_page(study):
    shutil.rmtree(study / "_runs")
    _record(study, "02_more", state="failed", saved=False, source="page")
    cell = _cells(study, "primary")["02_more"]
    assert (cell["state"], cell["reasons"]) == (
        "saved", ["a run from the page failed: the reason"])


def test_a_stage_that_makes_nothing_is_not_applicable(study):
    _built(study)
    _write_stage(study, "04_view", {"input": {"type": "csv", "filename": "c.csv", "index": "id"}})
    assert _cells(study, "primary")["04_view"]["state"] == "not_applicable"
    _write_stage(study, "00_view", {
        "input": {"type": "csv", "filename": "items.csv", "index": "id"}})
    assert _cells(study, "z")["00_view"]["state"] == "not_applicable"


# --- Variants ---


def test_a_store_that_is_a_folder(study):
    """Each file in it is an input, so a change to one of them is noticed."""
    store = study / "texts"
    store.mkdir()
    (store / "one.md").write_text("one")
    _edit_config(study, "02_more", lambda meta: meta.update(
        grounds={"type": "markdown_directory", "directory": ".", "filename": "texts"}))
    _run(_built(study))
    cache = FileCache()
    assert _states(study, "z", cache=cache)[1] == "current"
    (store / "one.md").write_text("two")
    cell = _cells(study, "z", cache=cache)["02_more"]
    assert (cell["state"], cell["reasons"]) == ("out_of_date", ["texts has changed"])


def test_shared_and_current(study):
    folder = _built(study)
    _run(folder)
    cells = _cells(study, "z")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "current", "current"]
    assert (cells["01_copy"]["source"], cells["01_copy"]["source_state"]) == ("primary", "saved")
    branch = pipeline_state(study)["branches"][1]
    assert branch["set"] == {"02_more": {"suffix": "z"}}
    assert (branch["declared"], branch["built"], branch["reuse"]) == (True, True, None)


def test_not_run_whether_or_not_the_folder_is_built(study):
    _declare(study, _entry("z", "z"))
    assert _states(study, "z") == ["shared", "not_run", "not_run"]
    assert pipeline_state(study)["branches"][1]["built"] is False
    prepare_variants(study)
    assert _states(study, "z") == ["shared", "not_run", "not_run"]


def test_out_of_date_and_upstream_out_of_date(study):
    folder = _built(study)
    _run(folder)
    _edit(study / "a.csv")
    cells = _cells(study, "z")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "out_of_date", "upstream_out_of_date"]
    assert cells["02_more"]["reasons"] == ["a.csv has changed"]
    assert cells["03_next"]["reasons"] == ["may need to be rerun, because 02_more is out of date"]


def test_a_result_that_has_gone_is_not_run(study):
    folder = _built(study)
    _run(folder)
    (folder / "b.csv").unlink()
    assert _states(study, "z") == ["shared", "not_run", "upstream_out_of_date"]


def test_settings_changed_since_the_folder_was_built(study):
    _run(_built(study))
    _declare(study, _entry("z", "w"))
    cells = _cells(study, "z")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "out_of_date", "upstream_out_of_date"]
    assert cells["02_more"]["reasons"] == ["settings changed since the folder was built"]
    # Built again, it still holds the rows made with the earlier settings.
    prepare_variants(study)
    cells = _cells(study, "z")
    assert cells["02_more"]["state"] == "out_of_date"
    assert "earlier settings" in cells["02_more"]["reasons"][0]


def test_saved_when_it_cannot_be_told(study):
    folder = _built(study)
    _run(folder)

    def forget_the_input(manifest):
        del manifest["stage_inputs"]["02_more"]["inputs"]["a.csv"]
        manifest["stage_inputs"]["02_more"]["run_id"] = "no-such-run"

    _set_manifest(folder, forget_the_input)
    cells = _cells(study, "z")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "saved", "saved"]
    assert cells["02_more"]["reasons"] == [
        "cannot tell whether a.csv has changed since this was made"]
    assert cells["03_next"]["reasons"] == ["cannot tell whether 02_more is current"]

    _set_manifest(folder, lambda m: m["stage_inputs"].pop("02_more"))
    cell = _cells(study, "z")["02_more"]
    assert (cell["state"], cell["reasons"]) == (
        "saved", ["there is no record of what this was made from"])


@pytest.mark.parametrize("make", [_by_hand, _declared])
def test_reused(study, make):
    z, _ = make(study)
    cells = _cells(study, "zt")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "reused", "current"]
    assert (cells["02_more"]["source"], cells["02_more"]["source_state"]) == ("z", "current")
    _rerun_source(study, z)
    cells = _cells(study, "zt")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "reused", "out_of_date"]
    assert cells["03_next"]["reasons"] == ["b.csv (reused from z) has changed"]


@pytest.mark.parametrize("make", [_by_hand, _declared])
def test_reused_from_a_variant_that_is_out_of_date(study, make):
    make(study)
    _edit(study / "a.csv")
    cells = _cells(study, "zt")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "reused", "upstream_out_of_date"]
    assert cells["02_more"]["source_state"] == "out_of_date"


def test_reuse_declared_but_not_built(study):
    _declare(study, _entry("z", "z"), _entry("zt", "z", "u", reuse="z"))
    cells = _cells(study, "zt")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "reused", "not_run"]
    assert (cells["02_more"]["source"], cells["02_more"]["source_state"]) == ("z", "not_run")


def test_links_that_cannot_be_relied_on(study, tmp_path):
    _, zt = _by_hand(study)
    link = zt / "b.csv"
    outside = tmp_path / "b.csv"
    shutil.copy(link, outside)
    link.unlink()
    link.symlink_to(outside)
    cells = _cells(study, "zt")
    assert (cells["02_more"]["state"], cells["03_next"]["state"]) == ("saved", "saved")
    link.unlink()
    link.symlink_to(tmp_path / "gone.csv")
    cells = _cells(study, "zt")
    assert [cells[s]["state"] for s in STAGES] == ["shared", "not_run", "out_of_date"]
    assert cells["03_next"]["reasons"] == ["b.csv has changed"]


def test_links_to_results_with_other_settings(study):
    _, zt = _by_hand(study)
    _set_manifest(study / "_variants" / "z", lambda m: m["set"]["02_more"].update(suffix="y"))
    cell = _cells(study, "zt")["02_more"]
    assert (cell["state"], cell["reasons"]) == ("out_of_date", ["settings differ from those of z"])


def test_a_folder_no_longer_declared_comes_last(study):
    _run(_built(study))
    _declare(study, _entry("a", "w"))
    branches = pipeline_state(study)["branches"]
    assert [(b["name"], b["declared"]) for b in branches] == [
        ("primary", True), ("a", True), ("z", False)]
    assert branches[2]["cells"]["02_more"]["state"] == "current"


def test_a_primary_only_stage_says_which_branches_ran_since(study):
    _write_stage(study, "04_gather", {
        "variants": "primary_only",
        "input": {"type": "csv", "filename": "c.csv", "index": "id"},
        "output": {"type": "csv", "filename": "d.csv", "index": "id"},
        "execute": ["_gather"],
    })
    shutil.copy(study / "c.csv", study / "d.csv")
    folder = _built(study)
    _run(folder)
    record = _record(study, "04_gather")
    record.data["finished_at"] = "2099-01-01T00:00:01Z"
    record.write()
    assert _cells(study, "z")["04_gather"]["state"] == "not_applicable"
    assert _cells(study, "primary")["04_gather"]["reasons"] == []
    record.data["started_at"] = record.data["finished_at"] = "2001-01-01T00:00:00Z"
    record.write()
    cell = _cells(study, "primary")["04_gather"]
    assert (cell["state"], cell["reasons"]) == ("saved", ["z has been run since this was made"])
    (study / "d.csv").unlink()
    cell = _cells(study, "primary")["04_gather"]
    assert (cell["state"], cell["reasons"]) == ("not_run", [])


# --- Runs that did not finish ---


@pytest.mark.parametrize(
    "kw, state, reason",
    [
        ({"state": "failed", "saved": False}, "failed", "the reason"),
        ({"state": "stopped", "saved": False}, "stopped", "the run was stopped"),
        ({"state": "stopped", "stopped": True}, "stopped", "the run was stopped"),
        ({"state": "failed", "buttons": [{"field": "f", "rows_failed": 2}]},
         "failed", "2 row(s) failed"),
        ({"state": "failed", "checks": [
            {"name": "size", "on_fail": "stop", "passed": False, "problems": ["3 is not 4"]}]},
         "failed", "check 'size' did not pass: 3 is not 4"),
        ({"checks": [
            {"name": "size", "on_fail": "stop", "passed": False, "accepted": "known"}]},
         "saved", "check 'size' did not pass, and was accepted"),
        ({"checks": [{"name": "size", "on_fail": "warn", "passed": False}]},
         "saved", "check 'size' did not pass"),
        ({"state": "partial", "buttons": [{"field": "f", "rows_failed": 2}]},
         "saved", "2 row(s) failed"),
        ({"state": "running", "saved": False}, "failed", "the run ended unexpectedly"),
        # Runs from a review page hold no lock, and may cover a single row.
        ({"state": "failed", "saved": False, "source": "page"},
         "saved", "a run from the page failed: the reason"),
        ({"state": "running", "source": "page"}, "saved", None),
    ],
)
def test_the_last_run_of_a_stage(study, kw, state, reason):
    _record(study, "02_more", **kw)
    cell = _cells(study, "primary")["02_more"]
    assert (cell["state"], cell["reasons"]) == (state, [reason] if reason else [])
    assert cell["last_run"]["state"] == kw.get("state", "completed")
    assert _states(study, "primary")[0] == "saved"


def test_a_later_run_clears_a_failure(study):
    record = _record(study, "02_more", state="failed", saved=False)
    record.data["started_at"] = "2001-01-01T00:00:00Z"
    record.write()
    assert _cells(study, "primary")["02_more"]["state"] == "saved"


# --- Runs in progress ---


def test_running_and_queued(study):
    folder = _built(study)
    with acquire_run_lock(folder, stages=["02_more", "03_next"]) as lock:
        lock.mark_stage_started("02_more", button_field="_more")
        lock.mark_progress("02_more", button_field="_more", rows_ok=1, rows_failed=0, rows_total=2)
        cells = _cells(study, "z")
        assert [cells[s]["state"] for s in STAGES] == ["shared", "running", "queued"]
        assert cells["02_more"]["progress"]["n_ok"] == 1
        run, = pipeline_progress(study)
        assert (run["branch"], run["state"], run["current_stage"]) == ("z", "running", "02_more")
        assert (run["stages"], run["progress"]["n_total"]) == (["02_more", "03_next"], 2)
        lock.mark_stage_saved("02_more")
        assert _states(study, "z")[1:] == ["not_run", "queued"]
    assert pipeline_progress(study) == []


def test_a_real_run_can_be_followed(study):
    """Read from inside the run, where its record and its lock both exist."""
    folder = _built(study)
    seen = {}

    def look(event, info):
        if event in ("button_started", "stage_saved"):
            seen[event, info["stage"]] = _states(study, "z")[1:]

    plan = plan_run(folder, count_rows=False)
    assert execute_run(plan, snapshot=False, on_event=look).state == "completed"
    assert seen["button_started", "02_more"] == ["running", "queued"]
    # Saved, but its inputs are recorded only once its checks have run.
    assert seen["stage_saved", "02_more"] == ["saved", "queued"]
    assert seen["button_started", "03_next"] == ["current", "running"]
    assert _states(study, "z") == ["shared", "current", "current"]


def test_a_shared_stage_shows_that_the_primary_is_running(study):
    _built(study)
    with acquire_run_lock(study, stages=["01_copy"]) as lock:
        lock.mark_stage_started("01_copy")
        cell = _cells(study, "z")["01_copy"]
        assert (cell["state"], cell["source_state"]) == ("shared", "running")


def test_a_killed_run_ended_unexpectedly_and_its_lock_is_left(study):
    lock = acquire_run_lock(study, stages=["02_more", "03_next"])
    lock.mark_stage_started("02_more")
    for name in ("lock.json", "status.json"):
        path = study / ".referia-run" / name
        path.write_text(json.dumps({**json.loads(path.read_text()), "pid": _dead_pid()}))
    before = _tree(study)
    state = pipeline_state(study)
    assert [(r["branch"], r["state"]) for r in state["runs"]] == [
        ("primary", "ended_unexpectedly")]
    assert _states(study, "primary") == ["saved", "failed", "saved"]
    assert _tree(study) == before


def test_working_out_the_state_changes_nothing(study):
    _by_hand(study)
    _edit(study / "a.csv")
    before = _tree(study)
    pipeline_state(study)
    pipeline_progress(study)
    assert _tree(study) == before


# --- The cache ---


def test_files_are_read_once_until_they_change(study, monkeypatch):
    from referia.assess import variants

    _run(_built(study))
    _settle(study)
    read = []
    real = variants._file_sha256
    monkeypatch.setattr(variants, "_file_sha256", lambda p: read.append(p) or real(p))
    cache = FileCache()
    first = pipeline_state(study, cache=cache)
    assert len(read) == len(set(read)) > 0
    read.clear()
    assert pipeline_state(study, cache=cache) == first
    assert read == []
    # The same size, and another time.
    text = (study / "a.csv").read_text()
    (study / "a.csv").write_text(text[:-2] + "?" + text[-1])
    assert len((study / "a.csv").read_text()) == len(text)
    assert _states(study, "z", cache=cache)[1] == "out_of_date"


def _settle(*roots: Path) -> None:
    for root in roots:
        for path in [root, *root.rglob("*")]:
            if path.is_file() and not path.is_symlink():
                os.utime(path, (1_000_000_000, 1_000_000_000))


def test_configs_are_resolved_once_for_all_variants_until_one_changes(study, monkeypatch):
    from referia.assess import variants

    _inherit_input(study, "03_next", "02_more")
    _declare(study, _entry("z", "z"), _entry("y", "y"))
    for folder in prepare_variants(study):
        _run(folder)
    _settle(study)
    opened = []
    real = variants._open_interface
    monkeypatch.setattr(
        variants, "_open_interface", lambda f, p, s: opened.append(s["id"]) or real(f, p, s))
    cache = FileCache()
    first = pipeline_state(study, cache=cache)
    assert sorted(opened) == ["02_more", "03_next"]
    assert pipeline_state(study, cache=cache) == first
    assert len(opened) == 2
    # The parent of 03_next: a change there changes what 03_next reads.
    _edit_config(study, "02_more", lambda meta: meta["output"].update(filename="other.csv"))
    os.utime(study / "02_more.md", (1_000_000_001, 1_000_000_001))
    changed = pipeline_state(study, cache=cache)
    assert sorted(opened[2:]) == ["02_more", "03_next"]
    assert changed == pipeline_state(study)


def test_a_folder_with_its_own_config_is_resolved_by_itself(study):
    from referia.assess import variants

    _inherit_input(study, "03_next", "02_more")
    _declare(study, _entry("z", "z"), _entry("y", "y"))
    folders = prepare_variants(study)
    own = folders[1] / "02_more.md"
    own.unlink()
    shutil.copy(study / "02_more.md", own)
    _edit_config(folders[1], "02_more", lambda meta: meta["output"].update(filename="own.csv"))
    _settle(study)
    cache = FileCache()
    reads = [
        variants._resolved_reads(f, study, variants.load_study_stages(f).metas["03_next"], cache)
        for f in folders
    ]
    assert ("b.csv" in reads[0], "own.csv" in reads[0]) == (True, False)
    assert ("b.csv" in reads[1], "own.csv" in reads[1]) == (False, True)


def test_configs_that_cannot_all_be_named_are_not_kept(study):
    """A cache that did not know every config could give an old answer."""
    from types import SimpleNamespace

    from referia.assess.variants import _config_files

    plain = SimpleNamespace(user_file="a.md", directory=str(study), _parent=None)
    assert _config_files(plain, {"meta": {}}, study) == {"a.md": study.resolve() / "a.md"}
    assert _config_files(plain, {"meta": {"inherit": {"filename": "b.md"}}}, study) is None
    several = SimpleNamespace(user_file=["a.md", "b.md"], directory=str(study), _parent=None)
    assert _config_files(several, {"meta": {}}, study) is None


def test_a_value_is_dropped_when_its_file_has_gone(tmp_path):
    path = tmp_path / "f"
    path.write_text("a")
    _settle(path)
    cache = FileCache()
    assert cache.get(path, Path.read_text) == "a"
    path.unlink()
    with pytest.raises(FileNotFoundError):
        cache.get(path, Path.read_text)


def test_a_file_that_may_still_be_changing_is_not_cached(tmp_path):
    path, reads = tmp_path / "f", []

    def read(p):
        reads.append(p)
        return p.read_text()

    cache = FileCache()
    path.write_text("a")
    assert [cache.get(path, read), cache.get(path, read)] == ["a", "a"]
    assert len(reads) == 2  # just written: a second write could leave the same time
    os.utime(path, (1_000_000_000, 1_000_000_000))
    assert [cache.get(path, read), cache.get(path, read)] == ["a", "a"]
    assert len(reads) == 3


# --- Things that are wrong ---


def test_a_folder_that_cannot_be_read_does_not_stop_the_rest(study):
    _run(_built(study, _entry("z", "z"), _entry("y", "y")))
    (study / "_variants/y/variant.yml").write_text("- not a mapping\n")
    branches = {b["name"]: b for b in pipeline_state(study)["branches"]}
    assert "not a mapping" in branches["y"]["problem"]
    assert branches["y"]["cells"]["02_more"]["state"] == "not_run"
    assert branches["z"]["cells"]["02_more"]["state"] == "current"


def test_a_declaration_that_is_refused_is_reported(study):
    _declare(study, _entry("z", "z"), _entry("y", "z", "u", reuse="nope"))
    state = pipeline_state(study)
    assert any("unknown variant 'nope'" in p for p in state["problems"])
    assert [b["name"] for b in state["branches"]] == ["primary", "z", "y"]


def test_a_variant_folder_or_an_empty_folder_is_refused(study, tmp_path):
    folder = _built(study)
    with pytest.raises(VariantError, match="give the primary study"):
        pipeline_state(folder)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(VariantError, match="no stages"):
        pipeline_state(empty)


# --- referia status ---


def _status(study: Path, capsys, *args) -> str:
    cli_main(["status", "--root", str(study), *args])
    return capsys.readouterr().out


def test_status_text(study, capsys):
    folder = _built(study)
    _run(folder)
    _edit(study / "a.csv")
    lines = _status(study, capsys).splitlines()
    assert lines[0].split() == ["Branch", *STAGES]
    assert lines[1].split() == ["primary", "saved", "saved", "saved"]
    assert lines[2].split() == ["z", "shared", "out", "of", "date", "upstream"]
    text = "\n".join(lines)
    assert "z/02_more  out of date: a.csv has changed" in text
    assert "To rerun: referia run --variant z --refresh" in text


def test_status_says_how_to_run_a_variant(study, capsys):
    _built(study)
    text = _status(study, capsys)
    assert text.splitlines()[2].split() == ["z", "shared", "not", "run", "not", "run"]
    assert "To run: referia run --variant z" in text


def test_status_json_and_one_branch(study, capsys):
    _run(_built(study))
    data = json.loads(_status(study, capsys, "--format", "json"))
    assert data == json.loads(json.dumps(pipeline_state(study)))
    data = json.loads(_status(study, capsys, "--format", "json", "--branch", "z"))
    assert [b["name"] for b in data["branches"]] == ["z"]
    with pytest.raises(SystemExit) as exc:
        cli_main(["status", "--root", str(study), "--branch", "nope"])
    assert exc.value.code == 2
    assert "no branch 'nope'" in capsys.readouterr().err


def test_status_shows_runs_in_progress(study, capsys):
    with acquire_run_lock(study, stages=["02_more"]) as lock:
        lock.mark_stage_started("02_more", button_field="_more")
        lock.mark_progress("02_more", button_field="_more", rows_ok=1, rows_failed=1, rows_total=4)
        text = _status(study, capsys)
    assert f"Running: primary, 02_more, 2 of 4 rows, 1 failed  ({lock.run_id})" in text
    assert "50%" in text


def test_status_of_a_folder_that_is_not_a_study(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli_main(["status", "--root", str(tmp_path)])
    assert exc.value.code == 2
    assert "no stages" in capsys.readouterr().err


def test_a_wide_grid_is_split_to_fit(study, capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "30")
    lines = _status(study, capsys).splitlines()
    assert max(len(line) for line in lines) <= 30
    assert sum(line.startswith("Branch") for line in lines) == 2


def test_every_state_has_a_label():
    assert set(STATE_LABELS) == {
        "running", "queued", "not_applicable", "shared", "failed", "stopped", "not_run",
        "out_of_date", "upstream_out_of_date", "reused", "current", "saved",
    }
