"""Tests for the default ``_compute`` candidate path under the development profile (CIP-002A)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from referia.assess.pipeline_run import open_stage_reviewer
from referia.cli import main
from referia.config.candidates import resolve_candidate_paths
from referia.web import run_routes
from referia.web.app import create_app

from test_cip002f_runner_write_guard import (  # noqa: F401  (fixtures and helpers)
    _primary_template,
    _variant,
    study,
)
from test_cip002f_serve_variants import clean_candidates  # noqa: F401  (fixture)


def _candidate(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.py").write_text(
        "from vongole import Spec\n"
        "from vongole.candidates import candidate\n\n"
        f'@candidate("{name}", Spec(inputs={{"x": "str"}}, outputs="str", effect="pure"))\n'
        f"def {name}(x=1):\n"
        '    return f"cand:{x}"\n',
        encoding="utf-8",
    )


def _names(cand_mod) -> set[str]:
    return set(cand_mod._CANDIDATES)


# -- choosing the paths ---------------------------------------------------------------


def test_default_needs_the_development_profile_and_the_folder(tmp_path):
    assert resolve_candidate_paths("development", None, tmp_path) is None
    (tmp_path / "_compute").mkdir()
    assert resolve_candidate_paths("development", None, tmp_path) == ["_compute"]
    for profile in (None, "restricted", "unrestricted"):
        assert resolve_candidate_paths(profile, None, tmp_path) is None


def test_explicit_paths_replace_the_default(tmp_path):
    (tmp_path / "_compute").mkdir()
    assert resolve_candidate_paths("development", ["_extra.py"], tmp_path) == ["_extra.py"]


# -- serving ---------------------------------------------------------------


@pytest.mark.parametrize("mode", ["root", "directory"])
def test_serve_loads_the_default_from_the_served_folder(
    tmp_path, monkeypatch, clean_candidates, mode  # noqa: F811
):
    served, elsewhere = tmp_path / "served", tmp_path / "elsewhere"
    _candidate(served / "_compute", "cand_served")
    _candidate(elsewhere / "_compute", "cand_cwd")
    monkeypatch.chdir(elsewhere)
    app = create_app(**{mode: str(served)}, compute_profile="development")
    assert app.state.candidate_paths == ["_compute"]
    assert _names(clean_candidates) == {"cand_served"}


@pytest.mark.parametrize("profile", [None, "restricted", "unrestricted"])
def test_serve_ignores_the_folder_under_other_profiles(
    tmp_path, clean_candidates, profile  # noqa: F811
):
    _candidate(tmp_path / "_compute", "cand_a")
    app = create_app(root=str(tmp_path), compute_profile=profile)
    assert app.state.candidate_paths is None
    assert _names(clean_candidates) == set()


def test_serve_with_an_explicit_path_skips_the_default(tmp_path, clean_candidates):  # noqa: F811
    _candidate(tmp_path / "_compute", "cand_a")
    _candidate(tmp_path / "_other", "cand_b")
    create_app(root=str(tmp_path), compute_profile="development", candidate_paths=["_other"])
    assert _names(clean_candidates) == {"cand_b"}


def test_only_a_missing_explicit_path_is_an_error(tmp_path, clean_candidates):  # noqa: F811
    app = create_app(root=str(tmp_path), compute_profile="development")
    assert app.state.candidate_paths is None
    with pytest.raises(ValueError, match="does not exist"):
        create_app(
            root=str(tmp_path), compute_profile="development", candidate_paths=["_compute"]
        )


def test_default_linked_outside_the_root_is_refused(tmp_path, clean_candidates):  # noqa: F811
    _candidate(tmp_path / "outside", "cand_out")
    root = tmp_path / "root"
    root.mkdir()
    (root / "_compute").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="outside project root"):
        create_app(root=str(root), compute_profile="development")
    assert _names(clean_candidates) == set()


def test_serve_variant_uses_the_project_root(study, clean_candidates):  # noqa: F811
    _candidate(study / "_compute", "cand_study")
    folder = _variant(study, "z", {"suffix": "z"})
    create_app(root=str(folder), project_root=str(study), compute_profile="development")
    assert _names(clean_candidates) == {"cand_study"}


@pytest.mark.parametrize("flag", ["--root", "--directory"])
def test_cli_serve_prints_the_default(
    tmp_path, monkeypatch, capsys, clean_candidates, flag  # noqa: F811
):
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    _candidate(tmp_path / "_compute", "cand_a")
    main(["serve", flag, str(tmp_path), "--compute-profile", "development"])
    assert "Candidate paths: _compute" in capsys.readouterr().out


# -- running ---------------------------------------------------------------


def _use_candidate(study_root: Path, name: str) -> None:
    """Point the second stage's button at candidate *name*."""
    import yaml

    page = study_root / "02_more.md"
    meta = yaml.safe_load(page.read_text(encoding="utf-8").split("---")[1])
    compute = meta["review"][1]["args"]["compute"]
    compute["function"] = name
    compute.pop("args", None)
    compute["row_args"] = {"x": "copied"}
    page.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n", encoding="utf-8")


def _run(*args: str) -> int:
    with pytest.raises(SystemExit) as exc:
        main(["run", *args, "--yes", "--no-snapshot"])
    return exc.value.code or 0


def test_cli_run_uses_the_default(study, monkeypatch, tmp_path, clean_candidates):  # noqa: F811
    _candidate(study / "_compute", "cand_run")
    _use_candidate(study, "cand_run")
    monkeypatch.chdir(tmp_path)
    args = ("--root", str(study), "--only", "02_more", "--refresh")
    assert _run(*args) != 0
    assert "cand:" not in (study / "b.csv").read_text(encoding="utf-8")
    assert _run(*args, "--compute-profile", "development") == 0
    assert "cand:" in (study / "b.csv").read_text(encoding="utf-8")


def test_variant_stage_uses_the_primary_study(study, clean_candidates):  # noqa: F811
    _candidate(study / "_compute", "cand_study")
    folder = _variant(study, "z", {"suffix": "z"})
    open_stage_reviewer(folder / "02_more.md", folder, compute_profile="development")
    assert _names(clean_candidates) == {"cand_study"}


def test_web_run_forwards_only_explicit_paths(tmp_path, clean_candidates):  # noqa: F811
    """The run may target a subfolder, so it works out its own default."""
    _candidate(tmp_path / "_compute", "cand_a")
    settings = {"to": None, "from_stage": None, "only": None,
                "refresh": False, "allow_partial": False}

    def _cmd(**kwargs):
        app = create_app(root=str(tmp_path), compute_profile="development", **kwargs)
        return run_routes._run_command(
            SimpleNamespace(app=app), tmp_path / "sub", settings, "rid"
        )

    default = _cmd()
    assert default[default.index("--compute-profile") + 1] == "development"
    assert "--candidate-path" not in default
    explicit = _cmd(candidate_paths=["_compute"])
    assert explicit[explicit.index("--candidate-path") + 1] == "_compute"


def test_served_page_can_call_a_default_candidate(study, clean_candidates):  # noqa: F811
    _candidate(study / "_compute", "cand_page")
    _use_candidate(study, "cand_page")
    app = create_app(root=str(study), compute_profile="development")
    with TestClient(app) as client:
        assert client.get("/02_more.md").status_code == 200
    reviewer = next(iter(app.state.reviewer_cache.values()))[1]
    assert reviewer._operator_candidate_paths == ["_compute"]
    assert sys.modules["_compute.cand_page"].__file__.startswith(str(study.resolve()))
