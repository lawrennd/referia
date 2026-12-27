"""Tests for CIP-002F step 3: saving never writes through a link out of a variant folder."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import execute_run, open_stage_reviewer, plan_run
from referia.assess.row_records import RowRecord, stage_records_path, write_stage_records
from referia.assess.variants import (
    SharedStoreError,
    assert_writable_store,
    find_variant_root,
)
from referia.web.app import create_app

from test_cip002f_runner_write_guard import (  # noqa: F401  (fixtures and helpers)
    _primary_hashes,
    _primary_template,
    _variant,
    study,
)


def _record(index: str = "a") -> RowRecord:
    return RowRecord(
        index=index, function="f", version="1", fields="x", settings="", prompt_hash="",
        finished="2026-12-25T00:00:00+00:00", reply_source="", model_version="",
    )


def _served(study: Path, stage_file: Path, root: Path) -> tuple[TestClient, object]:  # noqa: F811
    """A test client whose single reviewer is the one opened on *stage_file* in *root*."""
    app = create_app("02_more.md", str(study))
    client = TestClient(app)
    client.__enter__()
    app.state.reviewer = open_stage_reviewer(stage_file, root)
    return client, app


# -- the helper ---------------------------------------------------------------


def test_helper_allows_real_and_not_yet_created_stores(tmp_path):
    folder = tmp_path / "v"
    (folder / "_data").mkdir(parents=True)
    (folder / "b.csv").write_text("x", encoding="utf-8")
    assert_writable_store(folder / "b.csv", folder)
    assert_writable_store(folder / "later" / "new.csv", folder)
    assert_writable_store("b.csv", folder)


def test_helper_refuses_links_and_paths_outside(tmp_path):
    primary = tmp_path / "primary"
    primary.mkdir()
    (primary / "a.csv").write_text("x", encoding="utf-8")
    (primary / "dir").mkdir()
    folder = tmp_path / "v"
    folder.mkdir()
    (folder / "a.csv").symlink_to(primary / "a.csv")
    (folder / "dir").symlink_to(primary / "dir")

    with pytest.raises(SharedStoreError, match="a.csv is a link"):
        assert_writable_store(folder / "a.csv", folder)
    with pytest.raises(SharedStoreError, match="dir is a link") as under:
        assert_writable_store(folder / "dir" / "new.csv", folder)
    assert under.value.path.name == "new.csv"
    with pytest.raises(SharedStoreError, match="outside the variant folder"):
        assert_writable_store(primary / "a.csv", folder)
    with pytest.raises(SharedStoreError, match="outside the variant folder"):
        assert_writable_store("../primary/a.csv", folder)


def test_find_variant_root(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    (folder / "pages" / "deep").mkdir(parents=True)
    assert find_variant_root(folder) == folder
    assert find_variant_root(folder / "pages" / "deep") == folder
    assert find_variant_root(study) is None


# -- reviewer saves ---------------------------------------------------------------


def test_saving_an_upstream_page_is_refused_and_writes_nothing(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    before = _primary_hashes(study)
    reviewer = open_stage_reviewer(folder / "01_copy.md", folder)
    with pytest.raises(SharedStoreError):
        reviewer.save_flows()
    with pytest.raises(SharedStoreError):
        reviewer.save_cache_flows()
    assert _primary_hashes(study) == before
    assert (folder / "a.csv").is_symlink()


def test_saving_an_owned_stage_succeeds(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    assert execute_run(plan_run(folder), snapshot=False).state == "completed"
    before = _primary_hashes(study)
    reviewer = open_stage_reviewer(folder / "02_more.md", folder)
    reviewer.save_flows()
    assert not (folder / "b.csv").is_symlink()
    assert _primary_hashes(study) == before


def test_saving_in_the_primary_study_is_unaffected(study):  # noqa: F811
    reviewer = open_stage_reviewer(study / "02_more.md", study)
    reviewer.save_flows()
    reviewer = open_stage_reviewer(study / "01_copy.md", study)
    reviewer.save_flows()


# -- the web route ---------------------------------------------------------------


def test_web_save_of_an_upstream_page_explains_the_refusal(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    before = _primary_hashes(study)
    client, app = _served(study, folder / "01_copy.md", folder)
    try:
        response = client.post("/save")
    finally:
        client.__exit__(None, None, None)
    assert response.status_code == 200
    assert "Save refused" in response.text
    assert "shared with the primary run" in response.text
    assert "a.csv" in response.text
    assert "Traceback" not in response.text and str(study) not in response.text
    assert _primary_hashes(study) == before


def test_web_save_of_an_owned_stage_succeeds(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    assert execute_run(plan_run(folder), snapshot=False).state == "completed"
    client, app = _served(study, folder / "02_more.md", folder)
    try:
        response = client.post("/save")
    finally:
        client.__exit__(None, None, None)
    assert "Saved" in response.text


# -- row records ---------------------------------------------------------------


def test_row_records_are_not_written_through_a_link(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    linked = stage_records_path(folder, "01_copy")
    assert linked.is_symlink()
    before = _primary_hashes(study)
    assert write_stage_records(folder, "01_copy", [_record()], "run-1") is None
    assert linked.is_symlink()
    assert _primary_hashes(study) == before

    # A stage the variant owns still records its rows.
    owned = write_stage_records(folder, "02_more", [_record()], "run-1")
    assert owned is not None and not owned.is_symlink()
    assert _primary_hashes(study) == before
