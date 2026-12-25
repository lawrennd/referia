"""Tests for CIP-0032: the ``/variants`` page of a served study."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.variants import DEFAULT_VARIANTS_FILE, build_variant_folder, load_study_stages
from referia.web.app import create_app

from test_cip002f_runner_write_guard import _primary

VARIANTS = [
    {"name": "built", "set": {"02_more": {"suffix": "b"}}},
    {"name": "late", "set": {"02_more": {"suffix": "l"}}},
    {"name": "waiting", "set": {"02_more": {"suffix": "w"}}},
]


@pytest.fixture(scope="module")
def _template(tmp_path_factory) -> Path:
    return _primary(tmp_path_factory.mktemp("template") / "study")


@pytest.fixture
def study(_template, tmp_path) -> Path:
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


def _declare(root: Path, variants: list[dict]) -> None:
    path = root / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(variants, sort_keys=False), encoding="utf-8")


def _run_variant(root: Path, name: str) -> None:
    from referia.assess.variants import load_variants

    variant = next(v for v in load_variants(root, DEFAULT_VARIANTS_FILE) if v.name == name)
    folder = build_variant_folder(root, variant, load_study_stages(root))
    result = execute_run(plan_run(folder), snapshot=False)
    assert result.state == "completed", result.error


def _row(html: str, name: str) -> str:
    start = html.index(f"<code>{name}</code>")
    return html[start : html.index("</tr>", start)]


def test_page_lists_built_out_of_date_and_not_run_variants(study):
    _declare(study, VARIANTS)
    _run_variant(study, "built")
    # A shared input of the primary study changes after "built" has run.
    (study / "a.csv").write_text(
        (study / "a.csv").read_text(encoding="utf-8").replace("-c", "-q"), encoding="utf-8"
    )
    _run_variant(study, "late")

    with TestClient(create_app(root=str(study))) as client:
        resp = client.get("/variants")
        listing = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert 'class="status-out_of_date"' in _row(html, "built")
    assert 'class="status-current"' in _row(html, "late")
    assert 'class="status-not_run"' in _row(html, "waiting")
    assert "02_more" in _row(html, "built")
    # The study's listing links to the page.
    assert 'href="/variants"' in listing.text


def test_page_is_absent_for_a_study_without_variants(study):
    with TestClient(create_app(root=str(study))) as client:
        assert client.get("/variants").status_code == 404
        assert 'href="/variants"' not in client.get("/").text


def test_page_is_absent_when_the_variants_file_is_unreadable(study):
    path = study / DEFAULT_VARIANTS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("name: not-a-list\n", encoding="utf-8")
    with TestClient(create_app(root=str(study))) as client:
        assert client.get("/variants").status_code == 404
        listing = client.get("/")
    assert listing.status_code == 200
    assert 'href="/variants"' not in listing.text


def test_page_escapes_variant_names(study):
    _declare(study, [{"name": "<b>x</b>", "set": {"02_more": {"suffix": "x"}}}])
    with TestClient(create_app(root=str(study))) as client:
        html = client.get("/variants").text
    assert "<b>x</b>" not in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html
