"""Tests for CIP-002F step 4: page discovery and serving for variant folders."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referia.assess.variants import VARIANTS_DIRNAME
from referia.check import scan_configs
from referia.cli import _build_parser, main
from referia.config.files import iter_configs
from referia.config.permalinks import _SKIP_DIR_NAMES, build_permalink_tree, iter_markdown_under
from referia.web.app import create_app
from referia.web.path_safety import PathOutsideRootError, safe_path_under_root

from test_cip002f_runner_write_guard import (  # noqa: F401  (fixtures and helpers)
    _primary_hashes,
    _primary_template,
    _variant,
    study,
)


def _page(path: Path, permalink: str) -> None:
    path.write_text(
        f"---\nlayout: referia\npermalink: {permalink}\nreferia_config_version: 2\n---\n\nBody\n",
        encoding="utf-8",
    )


def _linked_variant(study_root: Path, name: str = "k60") -> Path:
    """A variant folder whose pages are links to the study's pages."""
    folder = study_root / VARIANTS_DIRNAME / name
    folder.mkdir(parents=True)
    for page in study_root.glob("*.md"):
        (folder / page.name).symlink_to(Path("..") / ".." / page.name)
    return folder


# -- page discovery ---------------------------------------------------------------


def test_skip_name_matches_the_variants_folder_name():
    assert VARIANTS_DIRNAME in _SKIP_DIR_NAMES


def test_permalink_scan_ignores_variants(tmp_path):
    _page(tmp_path / "01_turns.md", "/01_turns/")
    _page(tmp_path / "02_codes.md", "/02_codes/")
    _linked_variant(tmp_path)
    tree = build_permalink_tree(tmp_path)  # no duplicate-permalink error
    assert sorted(tree) == ["/01_turns/", "/02_codes/"]
    assert {p.name for p in iter_markdown_under(tmp_path)} == {"01_turns.md", "02_codes.md"}
    assert all(VARIANTS_DIRNAME not in p.parts for p in iter_markdown_under(tmp_path))


def test_a_variant_folder_can_still_be_scanned_as_a_root(tmp_path):
    _page(tmp_path / "01_turns.md", "/01_turns/")
    folder = _linked_variant(tmp_path)
    assert sorted(build_permalink_tree(folder)) == ["/01_turns/"]


def test_config_scans_ignore_variants(tmp_path):
    study_dir = tmp_path / "study"
    (study_dir / "a").mkdir(parents=True)
    (study_dir / "a" / "_referia.yml").write_text("review: []\n", encoding="utf-8")
    linked = study_dir / VARIANTS_DIRNAME / "k60" / "a"
    linked.mkdir(parents=True)
    (linked / "_referia.yml").symlink_to(Path("../../../a/_referia.yml"))
    found = [p.relative_to(study_dir) for p in iter_configs(study_dir)]
    assert found == [Path("a/_referia.yml")]
    assert [r["relative_path"] for r in scan_configs(str(study_dir))] == ["a/_referia.yml"]


def test_hub_listing_shows_each_page_once(tmp_path):
    study_dir = tmp_path / "study"
    (study_dir / "a").mkdir(parents=True)
    (study_dir / "a" / "_referia.yml").write_text(
        "title: Page A\ncurrent: true\nreview: []\n", encoding="utf-8"
    )
    linked = study_dir / VARIANTS_DIRNAME / "k60" / "a"
    linked.mkdir(parents=True)
    (linked / "_referia.yml").symlink_to(Path("../../../a/_referia.yml"))
    with TestClient(create_app(root=str(study_dir))) as client:
        html = client.get("/").text
    assert html.count("Page A") == 1
    assert VARIANTS_DIRNAME not in html


# -- serving a variant folder ---------------------------------------------------------------


def test_cli_parses_project_root():
    args = _build_parser().parse_args(
        ["serve", "--root", "_variants/k60", "--project-root", "."]
    )
    assert args.root == "_variants/k60"
    assert args.project_root == "."


def test_project_root_must_be_a_folder(tmp_path):
    with pytest.raises(NotADirectoryError, match="project root"):
        create_app(root=str(tmp_path), project_root=str(tmp_path / "missing"))


def test_variant_pages_are_served_from_the_variant_folder(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    app = create_app(root=str(folder), project_root=str(study))
    with TestClient(app) as client:
        for page in ("/01_copy.md", "/02_more.md"):
            assert client.get(page).status_code == 200
    # The reviewers work in the variant folder, never in the study the links lead to.
    directories = {rev._directory for _, rev in app.state.reviewer_cache.values()}
    assert directories == {str(folder.resolve())}


def test_variant_pages_need_the_project_root(study):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    with TestClient(create_app(root=str(folder))) as client:
        response = client.get("/02_more.md")
    assert response.status_code == 503
    assert "outside the allowed serve roots" in response.text


def test_links_out_of_an_ordinary_root_are_still_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "page.md").write_text("---\n---\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    (root / "page.md").symlink_to(outside / "page.md")
    with pytest.raises(PathOutsideRootError):
        safe_path_under_root(root, "page.md")
    with TestClient(create_app(root=str(root))) as client:
        assert client.get("/page.md").status_code == 400


def test_a_variant_link_may_only_lead_to_its_primary_study(study, tmp_path):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    other = tmp_path / "other.md"
    other.write_text("---\n---\n", encoding="utf-8")
    (folder / "stray.md").symlink_to(other)
    with TestClient(create_app(root=str(folder), project_root=str(study))) as client:
        assert client.get("/stray.md").status_code == 400


# -- candidate code ---------------------------------------------------------------


def _candidate_package(root: Path) -> None:
    pkg = root / "_compute"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        textwrap.dedent(
            """\
            from vongole import Spec
            from vongole.candidates import candidate

            @candidate("cip002f_echo", Spec(inputs={"x": "str"}, outputs="str", effect="pure"),
                       note="CIP-002F test candidate")
            def cip002f_echo(x=1):
                return f"cand:{x}"
            """
        ),
        encoding="utf-8",
    )


@pytest.fixture
def clean_candidates():
    cand_mod = pytest.importorskip("vongole.candidates")
    saved = dict(cand_mod._CANDIDATES)
    saved_path = list(sys.path)
    saved_modules = set(sys.modules)
    cand_mod.clear_candidates()
    try:
        yield cand_mod
    finally:
        cand_mod._CANDIDATES.clear()
        cand_mod._CANDIDATES.update(saved)
        sys.path[:] = saved_path
        for name in set(sys.modules) - saved_modules:
            sys.modules.pop(name, None)


def test_linked_candidate_code_needs_the_project_root(study, clean_candidates):  # noqa: F811
    _candidate_package(study)
    folder = _variant(study, "z", {"suffix": "z"})
    (folder / "_compute").symlink_to(Path("..") / ".." / "_compute")

    with pytest.raises(ValueError, match="outside project root"):
        create_app(
            root=str(folder), compute_profile="development", candidate_paths=["_compute"]
        )
    assert "cip002f_echo" not in clean_candidates._CANDIDATES

    create_app(
        root=str(folder),
        compute_profile="development",
        candidate_paths=["_compute"],
        project_root=str(study),
    )
    assert "cip002f_echo" in clean_candidates._CANDIDATES


def test_project_root_does_not_loosen_the_candidate_check(study, clean_candidates):  # noqa: F811
    folder = _variant(study, "z", {"suffix": "z"})
    outside = study.parent / "elsewhere.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outside project root"):
        create_app(
            root=str(folder),
            compute_profile="development",
            candidate_paths=["../../../elsewhere.py"],
            project_root=str(study),
        )


def test_cli_serve_reports_a_bad_project_root(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc_info:
        main(["serve", "--root", str(tmp_path), "--project-root", str(tmp_path / "nope")])
    assert exc_info.value.code == 1
    assert "project root" in capsys.readouterr().err


# -- CIP-0030: snapshots and run records are copies, not pages ----------------------


def test_skip_names_match_the_snapshot_and_run_folder_names():
    from referia.assess.run_record import RUNS_DIRNAME
    from referia.assess.snapshots import SNAPSHOTS_DIRNAME

    assert SNAPSHOTS_DIRNAME in _SKIP_DIR_NAMES
    assert RUNS_DIRNAME in _SKIP_DIR_NAMES


def test_permalink_scan_ignores_snapshots_and_runs(tmp_path):
    _page(tmp_path / "01_turns.md", "/01_turns/")
    for name in ("_snapshots/2026-12-25T000000-before-refresh", "_runs/run-1"):
        copy = tmp_path / name
        copy.mkdir(parents=True)
        _page(copy / "01_turns.md", "/01_turns/")
    assert sorted(build_permalink_tree(tmp_path)) == ["/01_turns/"]  # no duplicate error


def test_config_scan_ignores_snapshots_and_runs(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "_referia.yml").write_text("review: []\n", encoding="utf-8")
    for name in ("_snapshots/s1/a", "_runs/run-1/a"):
        copy = tmp_path / name
        copy.mkdir(parents=True)
        (copy / "_referia.yml").write_text("review: []\n", encoding="utf-8")
    found = [p.relative_to(tmp_path) for p in iter_configs(tmp_path)]
    assert found == [Path("a/_referia.yml")]
