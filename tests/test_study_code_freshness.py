"""Changes to the study's own compute code reach run records and variant freshness."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import execute_run, open_stage_reviewer, plan_run
from referia.assess.pipeline_state import pipeline_state
from referia.assess.run_record import RunRecord
from referia.assess.study_code import all_files, code_in_use, loaded_code, named_functions
from referia.assess.variants import (
    Variant,
    _modified_since_run,
    build_variant_folder,
    load_study_stages,
    read_variant_manifest,
    record_stage_inputs,
    stage_input_hashes,
    variant_freshness,
)
from referia.cli import main
from referia.web.app import create_app

from test_cip002d_pipeline_run import _button, _make_study, _write_stage

TAG = '''\
from vongole import Spec
from vongole.candidates import candidate
{extra}

@candidate("{name}", Spec(inputs={{"x": "str", "how": "any"}}, outputs="str", effect="{effect}"))
def {name}(x="", how=None):
    {body}
'''
CODE = {
    "_compute/__init__.py": "from _compute.tag import study_tag\n",
    "_compute/tag.py": TAG.format(
        name="study_tag", effect="external", extra="", body="from analysis.tags import mark\n    return f'{x}{mark}'"),
    "_compute/view.py": TAG.format(
        name="study_view", effect="pure", extra="from analysis.views import show", body="return show(x)"),
    "analysis/tags.py": "mark = '-t'\n",
    "analysis/views.py": "def show(x):\n    return f'[{x}]'\n",
}
TAG_FILES = ["_compute/tag.py", "analysis/tags.py"]


def _forget() -> None:
    """Forget the study's modules, as a new process would."""
    from vongole.candidates import clear_candidates

    clear_candidates()
    for name in list(sys.modules):
        if name.split(".")[0] in ("_compute", "analysis"):
            del sys.modules[name]


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    """``02_tag`` uses ``study_tag``, ``03_view`` uses ``study_view``, ``04_plain`` neither.

    Each reads ``01_copy``'s store, and none reads another's.
    """
    root = (tmp_path_factory.mktemp("template") / "study").resolve()
    _make_study(root)
    (root / "02_more.md").unlink()
    for name, text in CODE.items():
        _write(root, name, text)
    for stage, function in (("02_tag", "study_tag"), ("03_view", "study_view"), ("04_plain", "render_liquid")):
        button = _button("_go", "out", "{{ x }}{{ s }}", "copied", function=function)
        if function != "render_liquid":
            del button["args"]["compute"]["args"]
        else:
            button["args"]["compute"]["row_args"]["s"] = "s"
        params = root / "_data" / stage
        params.mkdir(parents=True)
        (params / "parameters.yml").write_text(yaml.safe_dump([{"index": "p", "s": "m"}]))
        _write_stage(root, stage, {
            "input": {"type": "csv", "filename": "a.csv", "index": "id"},
            "parameters": {"type": "yaml", "directory": f"_data/{stage}", "filename": "parameters.yml",
                           "index": "index", "select": "p"},
            "output": {"type": "csv", "filename": f"{stage}.csv", "index": "id", "columns": ["out"]},
            "review": [{"type": "Textarea", "field": "out"}, button],
            "execute": ["_go"],
        })
    (root / ".gitignore").write_text("_variants/\n_snapshots/\n")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "path", list(sys.path))
        _run(root)
    _forget()
    return root


@pytest.fixture
def study(_template, tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(sys, "path", list(sys.path))
    root = (tmp_path / "study").resolve()
    shutil.copytree(_template, root)
    yield root
    _forget()


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _run(folder: Path, *, on_event=None, profile="development", **kw):
    _forget()
    result = execute_run(
        plan_run(folder, count_rows=False, **kw), snapshot=False, compute_profile=profile, on_event=on_event)
    assert result.state == "completed", result.error
    return result


def _variant(study: Path) -> Path:
    settings = {stage: {"s": "z"} for stage in ("02_tag", "03_view", "04_plain")}
    return build_variant_folder(study, Variant("z", settings), load_study_stages(study))


@pytest.fixture
def folder(study) -> Path:
    folder = _variant(study)
    _run(folder)
    assert variant_freshness(folder)["status"] == "current"
    return folder


def _stage(folder: Path, stage: str) -> dict:
    """What the latest run of *stage* recorded."""
    runs = [yaml.safe_load(p.read_text()) for p in (folder / "_runs").glob("*/run.yml")]
    found = [(r["started_at"], r["run_id"], s) for r in runs for s in r["stages"] if s["id"] == stage]
    return max(found, key=lambda entry: entry[:2])[2]


def _as_before_this_change(folder: Path) -> None:
    """Take the code out of the variant's records."""
    path = folder / "variant.yml"
    manifest = yaml.safe_load(path.read_text())
    for record in manifest["stage_inputs"].values():
        record.pop("code", None)
    path.write_text(yaml.safe_dump(manifest, sort_keys=False))


def _set_code_times(study: Path, when: int) -> None:
    for name in CODE:
        os.utime(study / name, (when, when))


# -- recording ---------------------------------------------------------------


def test_a_run_records_the_files_behind_each_stage(study):
    code = _stage(study, "02_tag")["code"]
    assert sorted(code["files"]) == TAG_FILES
    assert list(code["candidates"]) == ["study_tag"]
    assert all(len(d) == 64 for d in [*code["files"].values(), *code["candidates"].values()])
    assert sorted(_stage(study, "03_view")["code"]["files"]) == ["_compute/view.py", "analysis/views.py"]
    assert "code" not in _stage(study, "04_plain")


def test_a_variant_records_the_primary_studys_code(study, folder):
    assert not (folder / "_compute/tag.py").is_symlink() or (folder / "_compute").is_symlink()
    assert _stage(folder, "02_tag")["code"] == _stage(study, "02_tag")["code"]
    record = read_variant_manifest(folder)["stage_inputs"]
    assert record["02_tag"]["code"] == _stage(study, "02_tag")["code"]["files"]
    assert "code" not in record["04_plain"]


def test_nothing_of_the_source_is_stored(study):
    assert "-t" not in str(_stage(study, "02_tag")["code"])


@pytest.mark.page_run_records
@pytest.mark.parametrize("button", ["populate", "populate-all"])
def test_page_buttons_record_the_code_too(study, button):
    _forget()
    before = set((study / "_runs").glob("*/run.yml"))
    app = create_app(root=str(study), compute_profile="development")
    with TestClient(app) as client:
        assert client.post(f"/02_tag.md/{button}/_go", data={"index": "r1"}).status_code == 200
    (new,) = set((study / "_runs").glob("*/run.yml")) - before
    (stage,) = yaml.safe_load(new.read_text())["stages"]
    assert sorted(stage["code"]["files"]) == TAG_FILES


def test_a_helper_edited_while_the_process_runs_is_recorded_as_loaded(study):
    """The process goes on using the helper that it imported."""
    old = _stage(study, "02_tag")["code"]["files"]
    _run(study, only="02_tag", refresh=True)
    _write(study, "analysis/tags.py", "mark = '-new'\n")
    reviewer = open_stage_reviewer(study / "02_tag.md", study, compute_profile="development")
    assert all_files(code_in_use(reviewer)) == old
    _forget()
    reviewer = open_stage_reviewer(study / "02_tag.md", study, compute_profile="development")
    assert all_files(code_in_use(reviewer)) != old


def test_reloading_a_page_notes_the_code_again(study):
    reviewer = open_stage_reviewer(study / "02_tag.md", study, compute_profile="development")
    old = code_in_use(reviewer)
    _write(study, "_compute/tag.py", CODE["_compute/tag.py"] + "\n")
    assert code_in_use(reviewer) == old
    reviewer.load_flows(reload=True)
    assert code_in_use(reviewer)["study_tag"]["_compute/tag.py"] != old["study_tag"]["_compute/tag.py"]


def test_only_the_development_profile_has_study_code(study):
    reviewer = open_stage_reviewer(study / "04_plain.md", study)
    assert code_in_use(reviewer) == {}


def test_a_candidate_called_indirectly_is_recorded(study):
    reviewer = open_stage_reviewer(study / "04_plain.md", study, compute_profile="development")
    assert code_in_use(reviewer) == {}
    reviewer.candidates_used = lambda: ["study_view"]
    assert sorted(all_files(code_in_use(reviewer))) == ["_compute/view.py", "analysis/views.py"]


def test_a_candidate_from_elsewhere_is_left_out(study, tmp_path):
    open_stage_reviewer(study / "02_tag.md", study, compute_profile="development")
    assert loaded_code(tmp_path / "other", ["study_tag"]) == {}


def test_code_that_cannot_be_read_does_not_close_the_stage(study, monkeypatch, caplog):
    def fail(*_args):
        raise OSError("gone")

    monkeypatch.setattr("referia.assess.study_code.loaded_code", fail)
    reviewer = open_stage_reviewer(study / "02_tag.md", study, compute_profile="development")
    assert reviewer._study_code == {}
    assert "gone" in caplog.text


def test_functions_are_found_wherever_they_are_named():
    interface = {
        "inherit": {"function": "not_a_stage_key"},
        "input": {"compute": {"function": "one"}},
        "review": [{"entries": [{"args": {"compute": [
            {"function": "two", "function_args": {"how": "three"}}, {"function": None}]}}]}],
        "compute": {"function": "one"},
    }
    assert named_functions(interface) == ["one", "two", "three"]


def test_a_page_record_holds_the_code_of_a_stage_without_any(tmp_path):
    record = RunRecord(tmp_path, "r", "page")
    assert record.stage_code("s", SimpleNamespace()) == {}
    assert record.data["stages"] == []


# -- freshness ---------------------------------------------------------------


@pytest.mark.parametrize("name", TAG_FILES)
def test_editing_a_candidate_or_its_helper_makes_its_stage_out_of_date(study, folder, name):
    _write(study, name, CODE[name] + "# edited\n")
    fresh = variant_freshness(folder)
    assert (fresh["status"], fresh["stale_stages"], fresh["changed"]) == ("out_of_date", ["02_tag"], [name])
    cells = next(b for b in pipeline_state(study)["branches"] if b["name"] == "z")["cells"]
    assert (cells["02_tag"]["state"], cells["02_tag"]["reasons"]) == ("out_of_date", [f"{name} has changed"])
    assert cells["03_view"]["state"] == cells["04_plain"]["state"] == "current"


def test_removing_a_helper_counts_as_a_change(study, folder):
    (study / "analysis/tags.py").unlink()
    assert variant_freshness(folder)["changed"] == ["analysis/tags.py"]


def test_code_that_no_stage_uses_changes_nothing(study, folder):
    _write(study, "_compute/__init__.py", "from _compute.tag import study_tag  # edited\n")
    _write(study, "_compute/unused.py", TAG.format(name="unused", effect="pure", extra="", body="return x"))
    assert variant_freshness(folder)["status"] == "current"


def test_stages_that_follow_are_stale_too(study):
    meta = yaml.safe_load((study / "04_plain.md").read_text().split("---")[1])
    meta["input"]["filename"] = "02_tag.csv"
    meta["review"][1]["args"]["compute"]["row_args"]["x"] = "out"
    meta["review"][1]["args"]["target"] = meta["review"][1]["args"]["compute"]["field"] = "after"
    meta["review"][0]["field"] = "after"
    meta["output"]["columns"] = ["after"]
    (study / "04_plain.md").write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n")
    _run(study)
    folder = _variant(study)
    _run(folder)
    _write(study, "analysis/tags.py", "mark = '-u'\n")
    cells = next(b for b in pipeline_state(study)["branches"] if b["name"] == "z")["cells"]
    assert cells["04_plain"]["state"] == "upstream_out_of_date"


def test_a_candidate_named_in_function_args_counts(study):
    meta = yaml.safe_load((study / "02_tag.md").read_text().split("---")[1])
    meta["review"][1]["args"]["compute"]["function_args"] = {"how": "study_view"}
    (study / "02_tag.md").write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n")
    folder = _variant(study)
    _run(folder)
    _write(study, "analysis/views.py", CODE["analysis/views.py"] + "# edited\n")
    assert variant_freshness(folder)["stale_stages"] == ["02_tag", "03_view"]


def test_refreshing_makes_the_stage_current_again(study, folder):
    _write(study, "analysis/tags.py", "mark = '-u'\n")
    result = _run(folder, only="02_tag")  # every row is filled, so this changes nothing
    assert [s.current for s in result.stages] == [False]
    assert variant_freshness(folder)["status"] == "out_of_date"
    result = _run(folder, only="02_tag", refresh=True)
    assert [s.current for s in result.stages] == [True]
    assert variant_freshness(folder)["status"] == "current"
    assert "-u" in (folder / "02_tag.csv").read_text()


def test_a_rerun_that_computes_nothing_keeps_the_stage_current(folder):
    before = read_variant_manifest(folder)["stage_inputs"]["02_tag"]["code"]
    assert [s.current for s in _run(folder, only="02_tag").stages] == [True]
    assert read_variant_manifest(folder)["stage_inputs"]["02_tag"]["code"] == before


def test_code_changed_during_the_run_leaves_the_stage_out_of_date(study):
    folder = _variant(study)

    def edit(event, info):
        if event == "button_started" and info["stage"] == "02_tag":
            _write(study, "analysis/tags.py", "mark = '-u'\n")

    current = {s.id: s.current for s in _run(folder, on_event=edit).stages}
    assert current == {"02_tag": False, "03_view": True, "04_plain": True}
    assert variant_freshness(folder)["stale_stages"] == ["02_tag"]


def test_a_partial_run_with_other_code_is_not_recorded(study, folder):
    """The rows filled earlier were made with the code in the record."""
    code = dict(read_variant_manifest(folder)["stage_inputs"]["02_tag"]["code"])
    code["analysis/tags.py"] = "0" * 64
    inputs = stage_input_hashes(folder, "02_tag")
    assert not record_stage_inputs(folder, "02_tag", "r", inputs, refreshed=False, code=code)
    assert read_variant_manifest(folder)["stage_inputs"]["02_tag"]["run_id"] != "r"


# -- records made before code was tracked -------------------------------------


def test_an_older_record_is_out_of_date_only_if_the_code_was_edited_since(study, folder):
    _as_before_this_change(folder)
    _set_code_times(study, 1_000_000_000)
    assert variant_freshness(folder)["status"] == "current"
    os.utime(study / "analysis/tags.py", (4_000_000_000, 4_000_000_000))
    fresh = variant_freshness(folder)
    assert (fresh["stale_stages"], fresh["changed"]) == (["02_tag"], ["analysis/tags.py"])


def test_filling_gaps_after_an_edit_does_not_bring_an_older_record_up_to_date(study, folder):
    _as_before_this_change(folder)
    _set_code_times(study, 1_000_000_000)
    os.utime(study / "analysis/tags.py", (4_000_000_000, 4_000_000_000))
    assert [s.current for s in _run(folder, only="02_tag").stages] == [False]
    assert "code" not in read_variant_manifest(folder)["stage_inputs"]["02_tag"]
    _set_code_times(study, 1_000_000_000)
    assert [s.current for s in _run(folder, only="02_tag").stages] == [True]
    assert sorted(read_variant_manifest(folder)["stage_inputs"]["02_tag"]["code"]) == TAG_FILES


def test_a_file_that_is_not_there_was_not_modified(folder):
    assert _modified_since_run([folder / "gone.csv"], folder, "r") == {folder / "gone.csv": False}


def test_an_older_record_whose_run_is_gone_cannot_be_judged(study, folder):
    _as_before_this_change(folder)
    shutil.rmtree(folder / "_runs")
    cells = next(b for b in pipeline_state(study)["branches"] if b["name"] == "z")["cells"]
    assert cells["02_tag"]["state"] == "saved"
    assert cells["02_tag"]["reasons"][0] == (
        "cannot tell whether _compute/tag.py has changed since this was made")
    assert cells["04_plain"]["state"] == "current"


def test_a_link_out_of_the_study_is_not_followed(study, folder, tmp_path):
    _as_before_this_change(folder)
    (tmp_path / "away.py").write_text("")
    (study / "_compute/away.py").symlink_to(tmp_path / "away.py")
    assert variant_freshness(folder)["status"] == "current"


def test_a_study_without_candidates_is_judged_as_before(study, folder):
    _as_before_this_change(folder)
    shutil.rmtree(study / "_compute")
    assert variant_freshness(folder)["status"] == "current"


# -- where it is shown ---------------------------------------------------------


def test_every_listing_agrees(study, folder, capsys):
    _write(study, "_data/10_multiverse/variants.yml", yaml.safe_dump(
        [{"name": "z", "set": {s: {"s": "z"} for s in ("02_tag", "03_view", "04_plain")}}]))
    _write(study, "analysis/tags.py", "mark = '-u'\n")
    main(["variants", "--root", str(study), "list"])
    assert "analysis/tags.py" in capsys.readouterr().out
    main(["variants", "--root", str(study), "--format", "json", "list"])
    listed = capsys.readouterr().out
    assert "analysis/tags.py" in listed and "out_of_date" in listed
    main(["status", "--root", str(study)])
    assert "analysis/tags.py has changed" in capsys.readouterr().out
