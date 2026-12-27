"""Tests for CIP-002A: development candidate profile, CLI flags, escalation refusal, and banner."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referia.assess.compute import Compute
from referia.assess.compute.stores import named_store_status
from referia.cli import _build_parser, main
from referia.web.app import create_app


def _write_candidate_module(root: Path, pkg_name: str, fn_name: str) -> None:
    pkg = root / pkg_name
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text(
        textwrap.dedent(
            f"""\
            from vongole import Spec
            from vongole.candidates import candidate

            @candidate(
                "{fn_name}",
                Spec(inputs={{"x": "str"}}, outputs="str", effect="pure"),
                note="CIP-002A test candidate",
            )
            def {fn_name}(x=1):
                return f"cand:{{x}}"
            """
        ),
        encoding="utf-8",
    )


def test_cli_parses_compute_profile_and_repeatable_candidate_path() -> None:
    parser = _build_parser()
    args = parser.parse_args(
        [
            "serve",
            "--root",
            "/tmp/example",
            "--compute-profile",
            "development",
            "--candidate-path",
            "_compute",
            "--candidate-path",
            "_extra.py",
        ]
    )
    assert args.compute_profile == "development"
    assert args.candidate_paths == ["_compute", "_extra.py"]


def test_cli_rejects_candidate_path_without_development_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["serve", "--root", str(tmp_path), "--candidate-path", "_compute"])
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "--candidate-path requires --compute-profile development" in err


def test_create_app_rejects_candidate_path_outside_root(tmp_path: Path) -> None:
    pytest.importorskip("vongole.candidates")
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="outside project root"):
        create_app(
            root=str(root),
            compute_profile="development",
            candidate_paths=["../outside.py"],
        )


def test_compute_refuses_page_level_development_or_candidate_paths() -> None:
    with pytest.raises(ValueError, match="compute_profile='development'"):
        Compute({"compute_profile": "development"}, load_seed_components=False)

    with pytest.raises(ValueError, match="candidate_paths"):
        Compute({"candidate_paths": ["_compute"]}, load_seed_components=False)


def test_named_store_status_includes_candidates_used_when_non_empty() -> None:
    plain = named_store_status({}, candidates_used=[])
    assert "candidates_used" not in plain

    flagged = named_store_status({}, candidates_used=["alpha_cand", "beta_cand"])
    assert flagged["candidates_used"] == {
        "label": "Unadmitted candidate compute invoked",
        "names": ["alpha_cand", "beta_cand"],
    }


def test_web_page_escalation_refused_with_503(tmp_path: Path) -> None:
    pytest.importorskip("vongole.candidates")
    stage = tmp_path / "escalate"
    stage.mkdir()
    (stage / "items.yml").write_text("- id: row1\n  x: hi\n", encoding="utf-8")
    (stage / "_referia.yml").write_text(
        textwrap.dedent(
            """\
            compute_profile: development
            input:
              type: yaml
              filename: items.yml
              index: id
            review:
              - type: Markdown
                value: "Should never load"
            """
        ),
        encoding="utf-8",
    )

    app = create_app(root=str(tmp_path), compute_profile="development")
    with TestClient(app) as client:
        resp = client.get("/escalate/")
        assert resp.status_code == 503


def test_development_populate_button_runs_candidate_and_renders_banner(
    tmp_path: Path,
) -> None:
    cand_mod = pytest.importorskip("vongole.candidates")
    saved_candidates = dict(cand_mod._CANDIDATES)
    saved_sys_path = list(sys.path)
    saved_modules = set(sys.modules)
    try:
        cand_mod.clear_candidates()
        _write_candidate_module(tmp_path, "_compute_t002a", "cip002a_echo")

        stage = tmp_path / "stage04"
        stage.mkdir()
        (stage / "input.yml").write_text(
            "- Name: singleton\n  seed_val: hello\n", encoding="utf-8"
        )
        (stage / "_referia.yml").write_text(
            textwrap.dedent(
                """\
                input:
                  type: yaml
                  filename: input.yml
                  index: Name
                output:
                  type: yaml
                  filename: output.yml
                  index: Name
                  columns:
                    - result_text
                review:
                  - type: PopulateButton
                    field: result_text
                    description: "Run candidate"
                    args:
                      compute:
                        function: cip002a_echo
                        field: result_text
                        row_args:
                          x: seed_val
                  - type: Textarea
                    field: result_text
                """
            ),
            encoding="utf-8",
        )

        # 1. Under development + candidate_paths, PopulateButton runs and surfaces banner.
        app_dev = create_app(
            root=str(tmp_path),
            compute_profile="development",
            candidate_paths=["_compute_t002a"],
        )
        with TestClient(app_dev) as client:
            r0 = client.get("/stage04/")
            assert r0.status_code == 200
            assert 'id="candidate-compute-banner"' in r0.text
            assert "Unadmitted compute used:" not in r0.text

            r_pop = client.post(
                "/stage04/populate/result_text", data={"index": "singleton"}
            )
            assert r_pop.status_code == 200
            assert "cand:hello" in r_pop.text
            assert 'id="candidate-compute-banner"' in r_pop.text
            assert "hx-swap-oob" in r_pop.text
            assert "Unadmitted compute used:" in r_pop.text
            assert "cip002a_echo" in r_pop.text

            r1 = client.get("/stage04/")
            assert r1.status_code == 200
            assert "Unadmitted compute used:" in r1.text
            assert "cip002a_echo" in r1.text

            reviewer = app_dev.state.reviewer_cache[
                str((stage / "_referia.yml").resolve())
            ][1]
            assert reviewer.candidates_used() == ["cip002a_echo"]
            status = reviewer._data._compute._named_store_status()
            assert status["candidates_used"]["names"] == ["cip002a_echo"]

        # 2. Under default restricted create_app, candidate is refused.
        app_restricted = create_app(root=str(tmp_path))
        with TestClient(app_restricted) as client:
            r_init = client.get("/stage04/")
            assert r_init.status_code == 200
            r_blocked = client.post(
                "/stage04/populate/result_text", data={"index": "singleton"}
            )
            # Either populate returns an error status fragment or HTTP error without running candidate
            assert "cand:hello" not in r_blocked.text
    finally:
        for mod_name in set(sys.modules) - saved_modules:
            if mod_name.startswith("_compute_t002a"):
                sys.modules.pop(mod_name, None)
        sys.path[:] = saved_sys_path
        cand_mod._CANDIDATES.clear()
        cand_mod._CANDIDATES.update(saved_candidates)
