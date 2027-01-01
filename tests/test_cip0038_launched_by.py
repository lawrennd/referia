"""Tests for CIP-0038 step 3: who launched each run."""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient

from referia import identity
from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.provenance import (
    format_index_records,
    format_provenance,
    index_records,
    stage_provenance,
)
from referia.assess.run_record import RunRecord, run_launchers, run_summary_path
from referia.cli import main as cli_main
from referia.identity import ACTOR_ENV, local_identity
from referia.web import run_routes
from referia.web.app import create_app
from referia.web.page_token import TOKEN_HEADER

from test_cip002d_pipeline_run import _make_study, _web_study, spawned  # noqa: F401
from test_cip0030_run_summary import _PANEL, _only_summary, _page_client, _page_reviewer


@pytest.fixture(autouse=True)
def os_user(monkeypatch):
    """No configured name, and an operating system user called ``osuser``."""
    monkeypatch.delenv(ACTOR_ENV, raising=False)
    monkeypatch.setattr(identity.getpass, "getuser", lambda: "osuser")


def _forget_launcher(root, run_id):
    """Make a run look as if it was made before launchers were recorded."""
    path = run_summary_path(root, run_id)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    del data["launched_by"]
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Local identity
# ---------------------------------------------------------------------------

def test_configured_name_wins_over_the_os_user(monkeypatch):
    assert local_identity() == "osuser"
    monkeypatch.setenv(ACTOR_ENV, "  Ada \n Example ")
    assert local_identity() == "Ada Example"
    monkeypatch.setenv(ACTOR_ENV, "   ")
    assert local_identity() == "osuser"


@pytest.mark.parametrize("error", [KeyError, OSError, ImportError])
def test_no_known_user_is_none_and_does_not_stop_a_run(tmp_path, monkeypatch, error):
    def _fail():
        raise error("no account")

    monkeypatch.setattr(identity.getpass, "getuser", _fail)
    assert local_identity() is None
    root = _make_study(tmp_path / "study")
    assert execute_run(plan_run(root), run_id="r-1").state == "completed"
    assert _only_summary(root)["launched_by"] is None
    (result,) = stage_provenance(root, "01_copy", ["copied"])
    assert result.groups[0].launched_by == ["unknown"]


# ---------------------------------------------------------------------------
# Every way of starting a run
# ---------------------------------------------------------------------------

def test_command_line_run_records_the_local_identity(tmp_path):
    root = _make_study(tmp_path / "study")
    with pytest.raises(SystemExit) as exc:
        cli_main(["run", "--root", str(root), "--yes"])
    assert exc.value.code in (0, None)
    summary = _only_summary(root)
    assert (summary["source"], summary["launched_by"]) == ("command", "osuser")


def test_run_button_passes_the_page_user_to_its_process(tmp_path, spawned, monkeypatch):  # noqa: F811
    """A's button press on B's server is A's run, run through the real command line."""
    root = _web_study(tmp_path)
    monkeypatch.setattr(run_routes, "_request_user", lambda _request: "-user a")
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        client.post("/run-pipeline/run/start")
    cmd, _log = spawned[0]
    with pytest.raises(SystemExit) as exc:
        cli_main(cmd[3:])
    assert exc.value.code in (0, None)
    summary = _only_summary(root)
    assert (summary["source"], summary["launched_by"]) == ("RunButton", "-user a")


def test_run_button_uses_the_servers_identity_until_sessions_exist(tmp_path, spawned, monkeypatch):  # noqa: F811
    root = _web_study(tmp_path)
    app = create_app(user_file="01_copy.md", directory=str(root))
    with TestClient(app, headers={TOKEN_HEADER: app.state.page_token}) as client:
        client.post("/run-pipeline/run/start")
        monkeypatch.setattr(identity.getpass, "getuser", lambda: "")
        client.post("/run-pipeline/run/start")
    assert "--launched-by=osuser" in spawned[0][0]
    assert not any(a.startswith("--launched-by") for a in spawned[1][0])


@pytest.mark.page_run_records
@pytest.mark.parametrize("route", ["/populate/_segment", "/populate-all/_segment"])
def test_page_buttons_record_the_launcher(tmp_path, route):
    patcher, client = _page_client(tmp_path, _page_reviewer(tmp_path))
    try:
        with client:
            client.post(route, data=_PANEL)
    finally:
        patcher.stop()
    summary = _only_summary(tmp_path)
    assert (summary["source"], summary["launched_by"]) == ("page", "osuser")


# ---------------------------------------------------------------------------
# referia provenance
# ---------------------------------------------------------------------------

@pytest.fixture
def two_launchers(tmp_path):
    """The same settings run twice: by ``ada`` for both rows, then by ``bob`` for r2."""
    import pandas as pd

    root = _make_study(tmp_path / "study")
    execute_run(plan_run(root), run_id="r-1", launched_by="ada")
    store = root / "a.csv"
    df = pd.read_csv(store)
    df.loc[df["id"] == "r2", "copied"] = None
    df.to_csv(store, index=False)
    execute_run(plan_run(root, only="01_copy"), run_id="r-2", launched_by="bob")
    return root


def test_provenance_names_launchers_without_splitting_groups(two_launchers):
    (result,) = stage_provenance(two_launchers, "01_copy", ["copied"])
    (group,) = result.groups
    assert group.rows == 2 and group.launched_by == ["ada", "bob"]
    assert group.to_dict()["launched_by"] == ["ada", "bob"]
    assert "launched by ada and bob" in format_provenance([result])


def test_index_records_name_the_launcher_of_the_latest_run(two_launchers):
    (rec,) = index_records(two_launchers, "01_copy", "r2")
    assert rec["launched_by"] == "bob"
    assert "  launched_by: bob" in format_index_records("r2", [rec])


def test_runs_without_the_field_show_unknown(two_launchers, capsys):
    _forget_launcher(two_launchers, "r-1")
    (result,) = stage_provenance(two_launchers, "01_copy", ["copied"])
    assert result.groups[0].launched_by == ["bob", "unknown"]
    with pytest.raises(SystemExit):
        cli_main(["provenance", "--root", str(two_launchers), "01_copy", "--index", "r1", "--format", "json"])
    (rec,) = json.loads(capsys.readouterr().out)["records"]
    assert rec["launched_by"] == "unknown"


def test_run_launchers_leaves_out_missing_runs(tmp_path):
    RunRecord.start(tmp_path, "command", "r-1", launched_by="ada")
    assert run_launchers(tmp_path, ["r-1", "gone", ""]) == {"r-1": "ada"}
