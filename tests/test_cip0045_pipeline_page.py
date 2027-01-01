"""CIP-0045 step 3: the read-only pipeline page, its stop buttons and the page token."""

from __future__ import annotations

import contextlib
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referia.assess.pipeline_state import pipeline_state
from referia.assess.runner import read_stop_request
from referia.web import state_worker
from referia.web.app import create_app
from referia.web.page_token import TOKEN_HEADER
from referia.web.state_worker import StateError, StateWorker

from test_cip002d_pipeline_run import _write_stage
from test_cip002f_two_owned_stages import _template  # noqa: F401  (fixture)
from test_cip0045_pipeline_state import _built, _run
from test_cip0045_reused_results import _declare, _declared, _entry, _rerun_source


@pytest.fixture
def study(_template, tmp_path) -> Path:  # noqa: F811
    root = tmp_path / "study"
    shutil.copytree(_template, root, symlinks=True)
    return root


class _Direct:
    """Works out the state in this process, which is quicker for tests."""

    def state(self, root):
        return pipeline_state(root)

    def close(self):
        pass


def _client(root: Path, worker=None, **kw) -> TestClient:
    app = create_app(root=str(root), **kw)
    app.state.state_worker = worker or _Direct()
    return TestClient(app, headers={TOKEN_HEADER: app.state.page_token})


def _results(client, url="/_pipeline") -> str:
    answer = client.post(f"{url}/state", data={"part": "results"})
    assert answer.status_code == 200
    return answer.text


def _seen(page: str) -> str:
    return re.search(r'"seen": "(\w+)"', html.unescape(page))[1]


def _running(folder: Path, pid: int | None = None, **status) -> str:
    """Make *folder* look as it does while the run ``r-9`` is in its second stage."""
    runtime = folder / ".referia-run"
    runtime.mkdir(exist_ok=True)
    run = {"run_id": "r-9", "pid": pid or os.getpid(), "started_at": "2026-12-31T10:00:00Z"}
    (runtime / "lock.json").write_text(json.dumps(run), encoding="utf-8")
    (runtime / "status.json").write_text(json.dumps({
        **run, "state": "running", "stages": ["02_more", "03_next"],
        "finished_stages": ["02_more"], "current_stage": "03_next",
        "progress": {"stage": "03_next", "n_ok": 3, "n_fail": 1, "n_total": 10}, **status,
    }), encoding="utf-8")
    return "r-9"


@pytest.fixture
def dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    return process.pid


# --- The page -------------------------------------------------------------------------


def test_page_comes_at_once_and_then_asks_for_the_results(study):
    class Never(_Direct):
        def state(self, root):
            raise AssertionError("the page must not wait for the results")

    with _client(study, Never()) as client:
        page = client.get("/_pipeline")
    assert page.status_code == 200
    assert "Pipeline: study" in page.text and "Nothing is running." in page.text
    assert 'hx-post="/_pipeline/state"' in page.text
    assert client.app.state.page_token in page.text


def test_grid_has_a_row_for_each_branch_and_says_why(study):
    _run(_built(study, _entry("z", "z"), _entry("later", "q")))
    (study / "a.csv").write_text(
        (study / "a.csv").read_text(encoding="utf-8").replace("-c", "-q"), encoding="utf-8"
    )
    with _client(study) as client:
        page = _results(client)
    assert 'aria-label="primary, 01_copy: saved"' in page
    assert 'aria-label="z, 01_copy: shared"' in page
    assert 'aria-label="z, 02_more: out of date"' in page
    assert 'aria-label="later, 02_more: not run"' in page
    assert "a.csv" in page
    assert "referia run --variant z --refresh" in page
    assert "referia run --variant later</code>" in page


def test_grid_names_the_branch_that_a_result_is_reused_from(study):
    z, zt = _declared(study)
    _rerun_source(study, z)
    with _client(study) as client:
        page = _results(client)
    assert 'aria-label="zt, 02_more: reused"' in page
    assert "It comes from <strong>z</strong>, where it is current." in page
    assert 'aria-label="zt, 03_next: out of date"' in page
    assert "b.csv (reused from z)" in page


def test_graph_is_drawn_from_the_same_state(study):
    _run(_built(study))
    with _client(study) as client:
        page = _results(client)
    drawn = re.findall(r'<a class="node state-(\w+)"[^>]*aria-label="([^"]*)"', page)
    assert [(s, label.split(".")[0]) for s, label in drawn] == [
        ("saved", "primary: saved"), ("saved", "primary: saved"),
        ("current", "z, suffix = z: current"),
    ]
    # Each box leads to the reason for its state.
    for key in re.findall(r'<a class="node[^>]*data-key="([\d-]+)"', page):
        assert f'id="detail-{key}"' in page


def test_stage_names_lead_to_their_pages(study):
    import yaml

    for name in ("01_copy", "02_more"):
        path = study / f"{name}.md"
        meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])
        _write_stage(study, name, {**meta, "permalink": f"/{name}/"})
    with _client(study, urls="permalink") as client:
        page = _results(client)
    assert '<a href="/01_copy/">01_copy</a>' in page
    assert ">03_next</a>" not in page


def test_names_and_settings_are_escaped(study):
    _declare(study, _entry("z", "<b>x</b>"))
    with _client(study) as client:
        page = _results(client)
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page


def test_two_studies_under_one_root_have_their_own_pages(study, tmp_path):
    other = tmp_path / "other"
    shutil.copytree(study, other, symlinks=True)
    _declare(other, _entry("elsewhere", "e"))
    with _client(tmp_path) as client:
        assert "Pipeline: study" in client.get("/_pipeline/study").text
        assert "Pipeline: other" in client.get("/_pipeline/other").text
        assert "elsewhere" in _results(client, "/_pipeline/other")
        assert "elsewhere" not in _results(client, "/_pipeline/study")


def test_page_is_absent_outside_a_study(study, tmp_path):
    (tmp_path / "empty").mkdir()
    with _client(tmp_path) as client:
        for name in ("empty", "missing", "%2e%2e/elsewhere"):
            assert client.get(f"/_pipeline/{name}").status_code == 404


def test_a_variant_folder_says_that_the_page_belongs_to_the_study(study):
    folder = _built(study)
    with _client(folder) as client:
        page = client.get("/_pipeline")
    assert "belongs to the primary study" in page.text
    assert "hx-post" not in page.text


def test_listing_links_to_the_page_of_a_study_that_can_be_run(study):
    with _client(study) as client:
        assert 'href="/_pipeline"' in client.get("/").text
    for path in study.glob("*.md"):
        path.unlink()
    _write_stage(study, "01_read", {"input": {"type": "json", "filename": "items.json"}})
    with _client(study) as client:
        assert "/_pipeline" not in client.get("/?current=0").text


def test_a_variant_folder_has_no_pipeline_of_its_own(study):
    from referia.web.pipeline_routes import has_pipeline

    assert has_pipeline(study)
    assert not has_pipeline(_built(study))


def test_many_branches_are_drawn_as_counts(study, monkeypatch):
    from referia.web import pipeline_routes

    _declare(study, _entry("y", "y"), _entry("z", "z"))
    draw = pipeline_routes.branch_graph
    monkeypatch.setattr(pipeline_routes, "branch_graph", lambda s: draw(s, max_branches=2))
    with _client(study) as client:
        page = _results(client)
    assert 'aria-label="2 branches: 2 not run. y, z"' in page


def test_listing_of_a_folder_links_to_its_study(study, tmp_path):
    from fastapi import Request

    from referia.web.pipeline_routes import pipeline_url
    from referia.web.routes import _pipeline_link

    app = create_app(root=str(tmp_path))
    request = Request({"type": "http", "app": app, "headers": []})
    assert _pipeline_link(request, "study/") == "/_pipeline/study"
    assert _pipeline_link(request, "") is None
    assert _pipeline_link(request, "../elsewhere") is None
    assert pipeline_url("a b/c") == "/_pipeline/a%20b/c"


def test_an_unreadable_variants_file_is_reported_without_the_study_path(study):
    path = study / "_data/10_multiverse/variants.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("name: not-a-list\n", encoding="utf-8")
    with _client(study, StateWorker()) as client:
        page = _results(client)
        client.app.state.state_worker.close()
    assert "Could not check the results" in page
    assert str(study) not in page


def test_an_unreadable_stage_still_gives_a_page(study, monkeypatch):
    from referia.web import pipeline_routes

    def fail(_folder):
        raise ValueError("bad stage")

    monkeypatch.setattr(pipeline_routes, "load_study_stages", fail)
    with _client(study) as client:
        assert client.get("/_pipeline").status_code == 200


def test_only_known_parts_are_answered(study):
    with _client(study) as client:
        assert client.post("/_pipeline/state", data={"part": "secrets"}).status_code == 400


def test_looking_changes_nothing(study, dead_pid):
    folder = _built(study)
    _run(folder)
    _running(folder, pid=dead_pid)

    def everything():
        return {
            p: (p.stat().st_mtime_ns, p.read_bytes()) for p in study.rglob("*") if p.is_file()
        }

    client = _client(study)  # the server keeps its log in the study
    before = everything()
    with client:
        client.get("/_pipeline")
        client.post("/_pipeline/state", data={"part": "progress"})
        _results(client)
    assert everything() == before


# --- Runs in progress -----------------------------------------------------------------


def test_a_run_started_elsewhere_is_shown_again_after_a_reload(study):
    _running(_built(study))
    with _client(study) as client:
        for _ in range(2):
            page = client.get("/_pipeline").text
            assert "Running: z" in page and "03_next" in page
            assert "4 of 10 rows, 1 failed" in page
            assert "1 of 2 stages finished" in page
            assert 'hx-trigger="every 2s"' in page
    with _client(study) as restarted:
        assert "Running: z" in restarted.get("/_pipeline").text


def test_rows_are_left_out_until_they_are_known(study):
    _running(study, progress=None)
    with _client(study) as client:
        page = client.get("/_pipeline").text
    assert "Running: primary" in page and "03_next</p>" in page and "<progress" not in page


def test_a_killed_run_is_shown_as_ended_unexpectedly(study, dead_pid):
    _running(study, pid=dead_pid)
    with _client(study) as client:
        page = client.get("/_pipeline").text
        assert "Ended unexpectedly: primary" in page
        assert "Stop now" not in page
        assert 'aria-label="primary, 03_next: failed"' in _results(client)


def test_the_end_of_a_run_started_here_is_noticed(study):
    class Ended:
        polled = False

        def poll(self):
            self.polled = True

    process = Ended()
    with _client(study) as client:
        client.app.state.pipeline_processes = {"r-1": process}
        client.get("/_pipeline")
    assert process.polled


def test_results_are_checked_again_only_when_a_run_moves_on(study):
    with _client(study) as client:
        seen = _seen(client.get("/_pipeline").text)

        def ask(seen):
            return client.post("/_pipeline/state", data={"part": "progress", "seen": seen})

        assert "HX-Trigger" not in ask(seen).headers
        _running(study)
        started = ask(seen)
        assert started.headers["HX-Trigger"] == "pipeline-changed"
        seen = _seen(started.text)
        _running(study, progress={"stage": "03_next", "n_ok": 9, "n_total": 10})
        assert "HX-Trigger" not in ask(seen).headers  # more rows, but no result yet
        (study / ".referia-run" / "marker.json").write_text("{}", encoding="utf-8")
        assert ask(seen).headers["HX-Trigger"] == "pipeline-changed"


# --- Stopping -------------------------------------------------------------------------


def _stop(client, **data):
    return client.post("/_pipeline/stop", data={"branch": "z", "run_id": "r-9", **data})


def test_stop_after_batch_asks_the_branch_that_was_chosen(study):
    folder = _built(study)
    _running(folder)
    with _client(study) as client:
        page = _stop(client)
    assert page.status_code == 200
    assert "Stopping after this batch" in page.text and "Stop now" in page.text
    asked = read_stop_request(folder, "r-9")
    assert (asked["mode"], asked["source"]) == ("after_batch", "pipeline_page")
    assert read_stop_request(study, "r-9") is None


def test_stop_now_ends_a_run_that_this_server_did_not_start(study):
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        _running(study, pid=process.pid)
        with _client(study) as client:
            page = _stop(client, branch="primary", mode="now").text
        assert "Stopping" in page and "Stop now" not in page
        assert process.wait(timeout=10) == -signal.SIGTERM
    finally:
        process.kill()
        process.wait()


def test_a_slow_stop_says_how_long_it_has_taken(study):
    _running(study, stop_requested={"mode": "now", "requested_at": "2026-12-31T10:00:00Z"})
    with _client(study) as client:
        assert "It has not ended after" in client.get("/_pipeline").text


def test_stopping_a_run_that_has_ended_does_nothing(study):
    _built(study)
    with _client(study) as client:
        for mode in ("after_batch", "now"):
            page = _stop(client, mode=mode)
            assert page.status_code == 200 and "Nothing is running." in page.text


def test_stopping_an_older_run_leaves_the_present_one(study):
    folder = _built(study)
    _running(folder)
    with _client(study) as client:
        _stop(client, run_id="r-8")
    assert read_stop_request(folder, "r-9") is None


@pytest.mark.parametrize("data", [
    {"mode": "later"}, {"branch": "nobody"}, {"branch": "../study"}, {"run_id": ""},
])
def test_a_stop_that_makes_no_sense_is_refused(study, data):
    _running(_built(study))
    with _client(study) as client:
        assert _stop(client, **data).status_code == 400


# --- The token ------------------------------------------------------------------------


@pytest.mark.parametrize("headers, allowed", [
    ({}, True),
    ({"Origin": "http://testserver"}, True),
    ({"Origin": "https://study.example", "X-Forwarded-Host": "study.example"}, True),
    ({"Origin": "http://elsewhere.example"}, False),
    ({"Origin": "null"}, False),
    ({TOKEN_HEADER: ""}, False),
    ({TOKEN_HEADER: "wrong"}, False),
    ({TOKEN_HEADER: "é".encode()}, False),
])
def test_a_stop_needs_the_token_and_our_own_page(study, headers, allowed):
    folder = _built(study)
    _running(folder)
    with _client(study) as client:
        answer = client.post(
            "/_pipeline/stop", data={"branch": "z", "run_id": "r-9"}, headers=headers
        )
    assert answer.status_code == (200 if allowed else 403)
    assert (read_stop_request(folder, "r-9") is not None) == allowed


@pytest.mark.parametrize("path", [
    "/run-pipeline/all/start", "/run-pipeline/all/stop",
    "/hub/run-pipeline/all/start", "/hub/run-pipeline/all/stop",
])
def test_run_buttons_need_the_token_too(study, path):
    with TestClient(create_app(root=str(study))) as client:
        assert client.post(path).status_code == 403


def test_review_pages_hold_the_token(study):
    import yaml

    path = study / "01_copy.md"
    meta = yaml.safe_load(path.read_text(encoding="utf-8").split("---")[1])
    _write_stage(study, "01_copy", {**meta, "permalink": "/01_copy/"})
    with _client(study, urls="permalink") as client:
        assert client.app.state.page_token in client.get("/01_copy/").text


def test_each_server_has_its_own_token(study):
    tokens = {create_app(root=str(study)).state.page_token for _ in range(2)}
    assert len(tokens) == 2


# --- The process that works out the state ---------------------------------------------


def test_other_requests_are_answered_meanwhile(study):
    started, finish = threading.Event(), threading.Event()

    class Slow(_Direct):
        def state(self, root):
            started.set()
            assert finish.wait(30)
            return super().state(root)

    with _client(study, Slow()) as client:
        answers = []
        asking = threading.Thread(target=lambda: answers.append(_results(client)))
        asking.start()
        try:
            assert started.wait(30)
            assert client.get("/health").status_code == 200
            assert "Nothing is running." in client.get("/_pipeline").text
            assert not answers
        finally:
            finish.set()
            asking.join(60)
    assert "primary" in answers[0]


def test_worker_gives_the_same_state_and_is_replaced_if_it_dies(study, tmp_path):
    worker = StateWorker()
    worker.close()  # nothing to close yet
    try:
        assert worker.state(str(study)) == pipeline_state(study)
        process = worker._process
        with pytest.raises(StateError, match="no stages"):
            worker.state(str(tmp_path))
        assert worker._process is process  # kept, with what it has read

        process.kill()
        process.join()
        assert worker.state(str(study))["root"] == str(study)
        assert worker._process is not process
    finally:
        last = worker._process
        worker.close()
    assert worker._process is None
    assert last.exitcode == 0


def _serve_and_end_slowly(connection):
    """Stands in for the worker on a busy machine, where ending takes seconds."""
    connection.send("started")
    with contextlib.suppress(EOFError):
        connection.recv()
    time.sleep(2)


def test_worker_that_is_slow_to_end_is_not_killed(monkeypatch):
    monkeypatch.setattr("referia.web.state_worker._serve", _serve_and_end_slowly)
    worker = StateWorker()
    worker._start()
    last = worker._process
    # Starting can take longer than the time that is allowed for ending.
    assert worker._connection.poll(60), "the process did not start"
    assert worker._connection.recv() == "started"
    worker.close()
    assert last.exitcode == 0


def test_worker_that_ends_while_working_says_so(study):
    worker = StateWorker()

    class Broken:
        def send(self, _root):
            pass

        def recv(self):
            raise EOFError

        def close(self):
            pass

    class Alive:
        alive = True

        def is_alive(self):
            return self.alive

        def join(self, timeout=None):
            pass

        def terminate(self):
            self.alive = False

    worker._connection, worker._process = Broken(), Alive()
    with pytest.raises(StateError, match="try again"):
        worker.state(str(study))
    assert worker._process is None


def test_worker_outlives_a_fault_and_tells_the_page_little(study, tmp_path, monkeypatch, capsys):
    class Pipe:
        def __init__(self, *asked):
            self.asked, self.answers = list(asked), []

        def recv(self):
            if not self.asked:
                raise EOFError
            return self.asked.pop(0)

        def send(self, answer):
            self.answers.append(answer)

    from referia.assess import pipeline_state as module

    def sometimes(root, **kw):
        if root == "bad":
            raise RuntimeError("secret detail")
        return pipeline_state(root, **kw)

    monkeypatch.setattr(module, "pipeline_state", sometimes)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    pipe = Pipe("bad", str(tmp_path), str(study))
    state_worker._serve(pipe)
    (none, fault), (_, known), (state, error) = pipe.answers
    assert none is None and "secret detail" not in fault
    assert "secret detail" in capsys.readouterr().err
    assert "no stages" in known
    assert error is None and state["branches"]


def test_server_closes_the_worker_when_it_ends(study):
    app = create_app(root=str(study))
    with TestClient(app):
        worker = app.state.state_worker
        worker._start()
        process = worker._process
    process.join(10)
    assert not process.is_alive()
