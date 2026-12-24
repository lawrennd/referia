"""CIP-0020: ``filters:`` / ``display.filter_defaults`` in form (non-list) layouts."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

import yaml
from fastapi.testclient import TestClient

from referia.config.interface import Interface
from referia.web.app import create_app

UNITS = [
    {"id": "a", "title": "Alpha", "kind": "x"},
    {"id": "b", "title": "Beta", "kind": "y"},
    {"id": "c", "title": "Gamma", "kind": "x"},
    {"id": "d", "title": "Delta", "kind": "y"},
]


def _write_config(tmp_path: Path, *, filters: bool = True, defaults: str = "") -> None:
    (tmp_path / "units.yml").write_text(yaml.safe_dump(UNITS))
    text = (
        "referia_config_version: 2\n"
        "title: Form filters\n"
        "strict_columns: false\n"
        "display:\n"
        "  layout: side_by_side\n"
        f"{defaults}"
        "input:\n"
        "  type: yaml\n"
        "  filename: units.yml\n"
        "  index: id\n"
        "output:\n"
        "  type: yaml\n"
        "  filename: scores.yml\n"
        "  index: id\n"
        "  columns: [complete]\n"
        "review:\n"
        "  - type: Checkbox\n"
        "    field: complete\n"
    )
    if filters:
        text += (
            "filters:\n"
            "  - field: complete\n"
            "    type: boolean\n"
            "  - field: kind\n"
            "    type: categorical\n"
        )
    (tmp_path / "_referia.yml").write_text(text)


def _selector_options(html: str) -> list[str]:
    select = re.search(r'<select id="index-select".*?</select>', html, re.S)
    assert select, "index selector missing"
    return re.findall(r'<option value="([^"]*)"', select.group(0))


def _counter(html: str) -> str:
    match = re.search(r'<div class="nav-counter">([^<]*)</div>', html)
    assert match, "nav counter missing"
    return match.group(1).strip()


def test_form_layout_without_filters_is_unchanged(tmp_path):
    _write_config(tmp_path, filters=False)
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    with TestClient(app) as client:
        html = client.get("/").text
        assert _selector_options(html) == ["a", "b", "c", "d"]
        assert _counter(html) == "1 / 4"
        assert 'class="panel-filters"' not in html


def test_categorical_filter_narrows_selector_and_count(tmp_path):
    _write_config(tmp_path)
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    with TestClient(app) as client:
        html = client.get("/").text
        assert 'class="panel-filters"' in html
        assert _counter(html) == "1 / 4"

        html = client.post("/filters", data={"filter__kind": "y"}).text
        assert _selector_options(html) == ["b", "d"]
        assert _counter(html) == "1 / 2"
        assert _selector_options(client.get("/indices").text) == ["b", "d"]


def test_excluded_current_row_snaps_to_nearest(tmp_path):
    _write_config(tmp_path)
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    with TestClient(app) as client:
        assert client.get("/record", params={"index": "d"}).status_code == 200
        html = client.post("/filters", data={"filter__kind": "x"}).text
        # Nothing after ``d`` is in the set, so the nearest earlier row wins.
        assert re.search(r'<option value="c" selected>', html)
        assert _counter(html) == "2 / 2"


def test_boolean_filter_default_and_save_out_of_set(tmp_path):
    _write_config(
        tmp_path,
        defaults="  filter_defaults:\n    complete: false\n",
    )
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    with TestClient(app) as client:
        html = client.get("/").text
        assert _selector_options(html) == ["a", "b", "c", "d"]

        resp = client.post("/field/complete", data={"complete": "true", "index": "a"})
        assert resp.status_code == 200
        reviewer = app.state.reviewer
        reviewer.set_index("a")
        assert reviewer.get_value("complete") in (True, "true", 1)

        html = client.get("/").text
        assert _selector_options(html) == ["b", "c", "d"]
        assert re.search(r'<option value="b" selected>', html)
        assert _counter(html) == "1 / 3"
        reviewer.set_index("a")
        assert reviewer.get_value("complete") in (True, "true", 1)


def test_empty_filter_result_shows_no_match(tmp_path):
    _write_config(tmp_path)
    app = create_app(user_file="_referia.yml", directory=str(tmp_path))
    with TestClient(app) as client:
        resp = client.post("/filters", data={"filter__kind": "z"})
        assert resp.status_code == 200
        assert "No records match the current filters." in resp.text
        assert 'class="panel-filters"' in resp.text

        cleared = client.post("/filters/clear").text
        assert _selector_options(cleared) == ["a", "b", "c", "d"]


def test_navigation_indices_error_falls_back_to_index_list():
    from referia.web.routes import _navigation_indices

    reviewer = MagicMock()
    reviewer.navigation_indices.side_effect = RuntimeError("bad filter")
    reviewer.index_list.return_value = ["a", "b"]
    assert _navigation_indices(reviewer) == ["a", "b"]


def test_form_filter_bar_error_renders_nothing():
    from referia.web.routes import _form_filter_bar_html

    reviewer = MagicMock()
    reviewer.get_filter_specs.return_value = [{"field": "kind"}]
    reviewer.get_sort_specs.side_effect = RuntimeError("bad sort")
    assert _form_filter_bar_html(reviewer) == ""


def test_inherit_does_not_carry_filters_or_display(tmp_path):
    parent = tmp_path / "parent"
    child = tmp_path / "child"
    parent.mkdir()
    child.mkdir()
    common = (
        "referia_config_version: 2\n"
        "strict_columns: false\n"
        "allocation:\n"
        "  type: fake\n"
        "  index: name\n"
        "  nrows: 1\n"
        "  cols:\n"
        "    - name\n"
    )
    (parent / "_referia.yml").write_text(
        common
        + "title: Parent\n"
        "display:\n"
        "  layout: inline_list\n"
        "  filter_defaults:\n"
        "    complete: false\n"
        "filters:\n"
        "  - field: complete\n"
        "    type: boolean\n"
    )
    (child / "_referia.yml").write_text(
        common + "title: Child\n" "inherit:\n" "  directory: ../parent\n"
    )
    iface = Interface.from_file(
        "_referia.yml", str(child), allowed_roots=[str(tmp_path.resolve())]
    )
    assert not iface._data.get("filters")
    display = iface._data.get("display") or {}
    assert "filter_defaults" not in display
    assert display.get("layout") != "inline_list"
