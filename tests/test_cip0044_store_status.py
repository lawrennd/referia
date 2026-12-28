"""CIP-0044 rule 6: ``store_status: true`` describes the stage, not a record."""

import textwrap

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from referia.assess import compute as compute_module
from referia.assess.web_review import WebReviewer
from referia.web.app import create_app

VIEW = "[{{ store_status.input.n_rows }} rows, saved {{ store_status.output.exists }}]"
OLD_WAY = """\
- type: precompute
  specifications:
  - field: store_status
    function: named_store_status
    refresh: true
"""


@pytest.fixture
def calls(monkeypatch):
    """Count how often the status is worked out."""
    seen = []
    real = compute_module.named_store_status

    def count(*args, **kwargs):
        seen.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(compute_module, "named_store_status", count)
    return seen


def write(root, setting="store_status: true\n", review="", columns="[Name, comment]", extra=""):
    root.mkdir(parents=True, exist_ok=True)
    (root / "input.csv").write_text("Name,title\na,Ann\nb,Bob\nc,Cat\n", encoding="utf-8")
    text = textwrap.dedent("""\
        referia_config_version: 2
        title: Status
        input:
          type: csv
          filename: input.csv
          index: Name
        output:
          type: csv
          filename: output.csv
          index: Name
          columns: {columns}
        viewer:
        - liquid: "{view}"
        review:
        - field: comment
          type: Textarea
        """).format(view=VIEW, columns=columns)
    (root / "_referia.yml").write_text(text + review + setting + extra, encoding="utf-8")
    return root


def reviewer_for(root, **kwargs):
    return WebReviewer(user_file="_referia.yml", directory=str(write(root, **kwargs)))


def view(reviewer):
    return reviewer.render_viewer_html(reviewer.get_viewer_specs()[0])


def test_views_read_it_for_every_record_and_it_is_worked_out_once(tmp_path, calls):
    reviewer = reviewer_for(tmp_path)
    for index in "abcab":
        reviewer.set_index(index)
        assert "3 rows" in view(reviewer)
        assert reviewer.get_value("store_status")["input"]["exists"] is True
        assert reviewer.get_row_data()["store_status"]["input"]["n_rows"] == 3
    assert len(calls) == 1


def test_it_is_not_worked_out_if_nothing_reads_it(tmp_path, calls):
    reviewer = reviewer_for(tmp_path)
    for index in "abc":
        reviewer.set_index(index)
        reviewer.run_compute_on_open()
    assert calls == []


def test_a_field_view_and_a_view_of_another_record_read_it(tmp_path):
    data = reviewer_for(tmp_path)._data
    assert data.view_to_value({"field": "store_status"})["input"]["n_rows"] == 3
    assert data.view_to_value({"field": "store_status"}, index="b")["input"]["n_rows"] == 3
    assert "3 rows" in data.view_to_value({"liquid": VIEW}, index="b")
    assert data.view_to_value({"field": "title"}, index="b") == "Bob"
    assert data.mapping()["store_status"]["input"]["n_rows"] == 3
    assert "store_status" not in data.mapping(names=["title"])
    assert data.mapping(names="store_status")["store_status"]["input"]["n_rows"] == 3


def test_a_listing_reads_it_only_if_it_asks_for_it(tmp_path):
    reviewer = reviewer_for(tmp_path)
    reviewer._listing_row_fields = {"title"}
    assert "store_status" not in reviewer.get_row_data()
    reviewer._listing_row_fields = {"title", "store_status"}
    assert "store_status" in reviewer.get_row_data()


def test_save_works_it_out_again(tmp_path, calls):
    reviewer = reviewer_for(tmp_path)
    assert "saved false" in view(reviewer).lower()
    reviewer.set_value("comment", "fine")
    assert "saved false" in view(reviewer).lower()
    reviewer.save_flows()
    assert "saved true" in view(reviewer).lower()
    assert len(calls) == 2


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.load_flows(reload=True),
        lambda r: r.save_cache_flows(),
        lambda r: r.run_populate({"compute": {"field": "comment", "function": "today"}}),
        lambda r: r.run_populate_batch(
            ["a", "b"], {"compute": {"field": "comment", "function": "today"}}
        ),
    ],
)
def test_what_can_change_the_files_works_it_out_again(tmp_path, calls, change):
    reviewer = reviewer_for(tmp_path)
    view(reviewer)
    change(reviewer)
    view(reviewer)
    view(reviewer)
    assert len(calls) == 2


def test_it_is_not_saved_and_is_not_a_change(tmp_path):
    reviewer = reviewer_for(tmp_path)
    view(reviewer)
    assert not reviewer.has_unsaved_changes()
    assert "store_status" not in reviewer._data.columns
    reviewer.set_value("comment", "fine")
    reviewer.save_flows()
    assert "store_status" not in pd.read_csv(tmp_path / "output.csv").columns


def test_a_column_left_from_the_pre_compute_does_not_hide_it(tmp_path):
    write(tmp_path)
    (tmp_path / "output.csv").write_text("Name,comment,store_status\na,x,old\n", encoding="utf-8")
    reviewer = reviewer_for(tmp_path, columns="[Name, comment, store_status]")
    assert "3 rows" in view(reviewer)
    assert reviewer.get_value("store_status")["input"]["n_rows"] == 3
    assert reviewer._data.get_value_column("store_status")["input"]["n_rows"] == 3
    assert not reviewer.has_unsaved_changes()


@pytest.mark.parametrize(
    "listed, strict, loads",
    [(True, "true", True), (False, "false", True), (False, "true", False)],
)
def test_a_strict_store_needs_a_saved_column_to_stay_listed(tmp_path, listed, strict, loads):
    """The advice in ``referia check`` and docs/usage/compute.rst rests on this."""
    write(tmp_path, columns="[Name, comment, store_status]" if listed else "[Name, comment]")
    config = tmp_path / "_referia.yml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace("  filename: output.csv\n", f"  filename: output.csv\n  strict_columns: {strict}\n"),
        encoding="utf-8",
    )
    (tmp_path / "output.csv").write_text("Name,comment,store_status\na,x,old\n", encoding="utf-8")
    if loads:
        reviewer = WebReviewer(user_file="_referia.yml", directory=str(tmp_path))
        assert "3 rows" in view(reviewer)
    else:
        with pytest.raises(ValueError, match="strict_columns"):
            WebReviewer(user_file="_referia.yml", directory=str(tmp_path))


def test_a_candidate_used_since_is_shown(tmp_path, monkeypatch):
    reviewer = reviewer_for(tmp_path)
    assert "candidates_used" not in reviewer.get_value("store_status")
    monkeypatch.setattr(reviewer._data._compute, "candidates_used", lambda: ["trial"], raising=False)
    assert reviewer.get_value("store_status")["candidates_used"]["names"] == ["trial"]


@pytest.mark.parametrize("setting", ["", "store_status: false\n", "store_status: 'yes'\n"])
def test_it_is_off_unless_it_is_true(tmp_path, calls, setting):
    reviewer = reviewer_for(tmp_path, setting=setting)
    assert reviewer.get_value("store_status") is None
    assert "store_status" not in reviewer.get_row_data()
    assert calls == []


def test_a_pre_compute_is_left_as_it_was(tmp_path):
    """It gives an empty result: bug 2026-12-28_store-status-pre-compute-is-empty."""
    reviewer = reviewer_for(tmp_path, setting="", review=OLD_WAY)
    reviewer.set_index("b")
    assert "store_status" in reviewer._data.columns
    assert isinstance(reviewer.get_value("store_status"), dict)


def test_the_setting_wins_over_a_pre_compute(tmp_path):
    reviewer = reviewer_for(tmp_path, review=OLD_WAY)
    for index in "ab":
        reviewer.set_index(index)
        assert "3 rows" in view(reviewer)


@pytest.mark.parametrize("layout", ["side_by_side", "inline_list"])
def test_the_page_shows_it(tmp_path, calls, layout):
    write(tmp_path, extra=f"display:\n  layout: {layout}\n")
    app = create_app(directory=str(tmp_path), user_file="_referia.yml")
    with TestClient(app) as client:
        assert "3 rows" in client.get("/").text
        for index in "bca":
            client.get(f"/record?index={index}")
        assert len(calls) == 1
        assert client.post("/reload").status_code == 200
        assert "3 rows" in client.get("/").text
    assert len(calls) == 2


def test_a_failure_gives_a_warning_and_the_record_is_shown(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("private/path")

    write(tmp_path)
    monkeypatch.setattr(compute_module, "named_store_status", fail)
    app = create_app(directory=str(tmp_path), user_file="_referia.yml")
    with TestClient(app) as client:
        html = client.get("/").text
    assert "Some values could not be worked out" in html
    assert "comment" in html and "private/path" not in html
