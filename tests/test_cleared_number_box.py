"""Clearing a number box stores a missing value, and the page still works."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.web.app import create_app
from referia.web.render import _render_float_text, _render_int_text
from referia.web.routes import _coerce_form_value

NUMBER_WIDGETS = [
    "IntText",
    "BoundedIntText",
    "IntSlider",
    "FloatText",
    "BoundedFloatText",
    "FloatSlider",
]

# ``fraction`` has a default of 0.1 in text_summarizer: 1 sentence of 10.
# At the stored 0.5 the summary has 5.
PAGE = """---
referia_config_version: 2
title: Number boxes
parameters:
  type: yaml
  directory: .
  filename: parameters.yml
  index: index
  select: only
input:
  type: yaml
  directory: .
  filename: input.yml
  index: Name
output:
  type: yaml
  directory: .
  filename: output.yml
  index: Name
  columns: [score, summary]
review:
  - type: precompute
    specifications:
      - function: text_summarizer
        field: summary
        refresh: true
        row_args:
          text: text
          fraction: fraction
  - type: BoundedIntText
    field: size
    args: {description: Size, min: 1, max: 99}
  - type: BoundedFloatText
    field: fraction
    args: {description: Fraction}
  - type: BoundedIntText
    field: score
    args: {description: Score}
  - type: Textarea
    field: summary
    args: {description: Summary}
---
"""
TEXT = " ".join(f"Sentence number {word} is here." for word in "abcdefghij")


@pytest.fixture
def study(tmp_path: Path) -> Path:
    (tmp_path / "page.md").write_text(PAGE)
    _write(tmp_path, "parameters", [{"index": "only", "size": 40, "fraction": 0.5}])
    _write(tmp_path, "input", [{"Name": name, "text": TEXT} for name in "xy"])
    _write(tmp_path, "output", [{"Name": "x", "score": 4}, {"Name": "y", "score": 5}])
    return tmp_path


def _write(study: Path, store: str, rows: list[dict]) -> None:
    (study / f"{store}.yml").write_text(yaml.safe_dump(rows))


def _rows(study: Path, store: str) -> list[dict]:
    return yaml.safe_load((study / f"{store}.yml").read_text())


def _app(study: Path) -> TestClient:
    return TestClient(
        create_app(directory=str(study), user_file="page.md"),
        raise_server_exceptions=False,
    )


def _boxes(client: TestClient) -> dict[str, str]:
    page = client.get("/")
    assert page.status_code == 200
    return dict(
        re.findall(r'<input type="number"[^>]*name="(\w+)"[^>]*value="([^"]*)"', page.text)
    )


def _type(client: TestClient, **values: str) -> None:
    for field, value in values.items():
        answer = client.post(f"/field/{field}", data={field: value, "index": "x"})
        assert answer.status_code == 200
        assert "Updated" in answer.text


@pytest.mark.parametrize("widget", NUMBER_WIDGETS)
@pytest.mark.parametrize("raw", ["", "  "])
def test_an_empty_number_is_missing(widget, raw):
    assert _coerce_form_value(raw, {"type": widget, "field": "n"}) is None


@pytest.mark.parametrize("widget", NUMBER_WIDGETS)
def test_zero_is_not_missing(widget):
    value = _coerce_form_value("0", {"type": widget, "field": "n"})
    assert value == 0 and value is not None


def test_an_empty_text_is_still_text():
    assert _coerce_form_value("", {"type": "Textarea", "field": "t"}) == ""


@pytest.mark.parametrize("render", [_render_int_text, _render_float_text])
@pytest.mark.parametrize("value", [None, float("nan"), "", " "])
def test_a_missing_number_shows_an_empty_box(render, value):
    assert 'value=""' in render({"field": "n"}, value)


def test_zero_is_shown_as_zero():
    assert 'value="0"' in _render_int_text({"field": "n"}, 0)
    assert 'value="0.0"' in _render_float_text({"field": "n"}, 0.0)


def test_cleared_boxes_are_saved_as_missing(study):
    with _app(study) as client:
        assert _boxes(client) == {"size": "40", "fraction": "0.5", "score": "4"}
        _type(client, size="", fraction="", score="")
        assert set(_boxes(client).values()) == {""}
        assert client.post("/save").status_code == 200

    (parameters,) = _rows(study, "parameters")
    assert parameters["size"] is None and parameters["fraction"] is None
    first, second = _rows(study, "output")
    assert first.get("score") is None
    assert second["score"] == 5

    with _app(study) as client:
        assert set(_boxes(client).values()) == {""}
        _type(client, size="7", fraction="0", score="0")
        client.post("/save")
    (parameters,) = _rows(study, "parameters")
    assert parameters["size"] == 7 and parameters["fraction"] == 0
    assert _rows(study, "output")[0]["score"] == 0


def test_a_compute_uses_its_default_for_a_cleared_number(study):
    def sentences() -> int:
        with _app(study) as client:
            assert client.get("/").status_code == 200
            client.post("/save")
        return _rows(study, "output")[0]["summary"].count("Sentence number")

    assert sentences() == 5
    with _app(study) as client:
        _type(client, fraction="")
        client.post("/save")
    assert sentences() == 1


def test_a_store_that_holds_an_empty_string_opens(study):
    _write(study, "parameters", [{"index": "only", "size": "", "fraction": 0.5}])
    with _app(study) as client:
        assert _boxes(client)["size"] == ""
