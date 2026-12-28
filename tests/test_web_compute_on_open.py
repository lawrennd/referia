"""The top-level ``compute:`` runs for each record that is opened.

Bug 2026-12-28_top-level-compute-first-record-only: it ran at load, for the first
record only, so every other record in a side-by-side review kept blank values.
"""

import textwrap
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from referia.web.app import create_app
from referia.web.routes import _compute_shown_record

GREET = """\
compute:
- field: note
  function: render_liquid
  args:
    template: "Hi {{ who }}"
  row_args:
    who: title
"""


def _write_review(root: Path, compute: str = GREET, extra: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "input.csv").write_text(
        "Name,title,keep\na,Ann,true\nb,Bob,true\nc,Cat,false\n", encoding="utf-8"
    )
    (root / "output.csv").write_text("Name,note,comment\na,,\nb,,\nc,typed,\n", encoding="utf-8")
    config = textwrap.dedent(
        """\
        referia_config_version: 2
        input:
          type: csv
          filename: input.csv
          index: Name
        output:
          type: csv
          filename: output.csv
          index: Name
          columns:
            - note
            - comment
        review:
          - type: Text
            field: note
          - type: Text
            field: comment
        """
    )
    (root / "_referia.yml").write_text(config + compute + extra, encoding="utf-8")
    return root


@pytest.fixture(params=["single", "root"])
def serve(request, tmp_path):
    """Serve a review, and return ``(open_page, reviewer)`` in each server mode."""
    clients = []

    def start(**kwargs):
        if request.param == "single":
            _write_review(tmp_path, **kwargs)
            app, prefix = create_app("_referia.yml", str(tmp_path)), ""
        else:
            _write_review(tmp_path / "study", **kwargs)
            app, prefix = create_app(root=str(tmp_path)), "/study"
        client = TestClient(app)
        client.__enter__()
        clients.append(client)

        def send(path, method="get", **kw):
            response = getattr(client, method)(f"{prefix}{path}", **kw)
            assert response.status_code == 200, response.text
            return response.text

        def reviewer():
            if request.param == "single":
                return app.state.reviewer
            return next(iter(app.state.reviewer_cache.values()))[1]

        send("/")
        return send, reviewer

    yield start
    for client in clients:
        client.__exit__(None, None, None)


def _open(send, index):
    return send("/record", params={"index": index})


def _notes(reviewer) -> list:
    data = reviewer()._data
    notes = [data.get_cell(index, "note") for index in ("a", "b", "c")]
    return [None if pd.isna(note) or note == "" else note for note in notes]


def _count_runs(monkeypatch):
    """List the record that each run of the top-level compute is for."""
    from referia.assess.compute import Compute

    runs = []
    run = Compute.run

    def counted(self, data, interface, **where):
        if "compute" in interface:
            runs.append(data.get_index())
        return run(self, data, interface, **where)

    monkeypatch.setattr(Compute, "run", counted)
    return runs


def test_opening_a_record_runs_the_compute_for_it(serve):
    send, reviewer = serve()
    # Loading works out the first record only.
    assert _notes(reviewer) == ["Hi Ann", None, "typed"]
    assert "Hi Bob" in _open(send, "b")
    assert _notes(reviewer) == ["Hi Ann", "Hi Bob", "typed"]


def test_a_page_address_that_names_a_record_runs_it(serve):
    send, reviewer = serve()
    assert "Hi Bob" in send("/", params={"index": "b"})
    assert _notes(reviewer) == ["Hi Ann", "Hi Bob", "typed"]


def test_a_value_already_there_is_kept(serve):
    send, reviewer = serve()
    _open(send, "c")
    assert _notes(reviewer)[2] == "typed"


@pytest.mark.parametrize("setting", ["refresh: true", "memo: inputs"])
def test_refresh_and_memo_replace_a_value(serve, setting):
    send, reviewer = serve(compute=GREET + f"  {setting}\n")
    assert _notes(reviewer)[2] == "typed"
    _open(send, "c")
    assert _notes(reviewer) == ["Hi Ann", None, "Hi Cat"]


def test_it_runs_once_each_time_a_record_is_opened(serve, monkeypatch):
    runs = _count_runs(monkeypatch)
    send, _ = serve()
    assert runs == ["a"]
    _open(send, "b")
    _open(send, "b")  # the page is drawn again, but the record was already open
    _open(send, "a")
    assert runs == ["a", "b", "a"]


def test_lists_and_filters_do_not_run_it(serve, monkeypatch):
    runs = _count_runs(monkeypatch)
    _, reviewer = serve(extra="filters:\n- field: keep\n  type: boolean\n")
    reviewer().navigation_indices()
    reviewer().working_indices()
    reviewer().get_rows()
    assert runs == ["a"]
    assert _notes(reviewer) == ["Hi Ann", None, "typed"]


def test_a_save_to_another_record_runs_it_only_when_that_record_is_shown(serve, monkeypatch):
    runs = _count_runs(monkeypatch)
    send, reviewer = serve()
    send(
        "/field/comment",
        "post",
        data={"index": "b", "_referia_scope": "panel", "comment": "from another tab"},
    )
    assert runs == ["a"]
    _open(send, "b")
    assert runs == ["a", "b"]
    assert _notes(reviewer)[1] == "Hi Bob"


def test_a_record_that_the_filters_leave_out_is_not_run(serve):
    send, reviewer = serve(
        compute=GREET + "  refresh: true\n",
        extra="filters:\n- field: keep\n  type: boolean\n"
        "display:\n  filter_defaults:\n    keep: 'true'\n",
    )
    send("/", params={"index": "c"})  # moves to b, the nearest record it may show
    assert reviewer().get_index() == "b"
    assert _notes(reviewer) == ["Hi Ann", "Hi Bob", "typed"]


def test_an_inline_list_runs_every_record_at_load_and_not_again(serve, monkeypatch):
    runs = _count_runs(monkeypatch)
    send, reviewer = serve(extra="display:\n  layout: inline_list\n")
    assert _notes(reviewer) == ["Hi Ann", "Hi Bob", "typed"]
    assert sorted(runs) == ["a", "b", "c"]
    _open(send, "b")
    assert sorted(runs) == ["a", "b", "c"]


def test_a_reload_runs_the_record_that_is_open(serve):
    send, reviewer = serve()
    _open(send, "b")
    reviewer().load_flows(reload=True)
    assert _notes(reviewer) == [None, "Hi Bob", "typed"]
    _open(send, "a")
    assert _notes(reviewer) == ["Hi Ann", "Hi Bob", "typed"]


def test_the_values_are_saved(serve):
    send, reviewer = serve()
    _open(send, "b")
    reviewer().save_flows()
    saved = pd.read_csv(Path(reviewer()._directory) / "output.csv", index_col=0)
    assert list(saved["note"]) == ["Hi Ann", "Hi Bob", "typed"]


def test_a_compute_that_fails_still_shows_the_record(serve, monkeypatch, caplog):
    from referia.assess.compute import Compute

    send, reviewer = serve()

    def fail(self, data, interface, **where):
        raise KeyError("do not show this")

    monkeypatch.setattr(Compute, "run", fail)
    html = _open(send, "b")
    assert "do not show this" not in html
    assert reviewer().get_index() == "b"
    assert _notes(reviewer)[1] is None
    assert "Computing values for index b failed" in caplog.text


PRECOMPUTE_THAT_FAILS = """\
  - type: precompute
    specifications:
    - field: comment
      function: render_liquid
      on_error: empty
      refresh: true
      args:
        template: "x"
      row_args:
        who: no_such_column
"""


def test_notices_from_the_pre_computes_are_kept(serve):
    # The status bar does not show them yet: 2026-12-28_compute-failure-notice-not-shown.
    send, reviewer = serve(compute=PRECOMPUTE_THAT_FAILS + GREET)
    _open(send, "b")
    notices = reviewer()._data._compute.on_error_notices
    assert [notice["index"] for notice in notices] == ["b"]
    assert _notes(reviewer)[1] == "Hi Bob"


def test_a_reviewer_with_a_compute_attribute_gets_a_notice():
    def fail():
        raise RuntimeError

    reviewer = SimpleNamespace(
        run_compute_on_open=fail, get_index=lambda: "b", compute=SimpleNamespace()
    )
    _compute_shown_record(reviewer)
    assert reviewer.compute.on_error_notices == [{"function": "", "index": "b"}]


@pytest.mark.parametrize(
    "setting, expected",
    [("", "mine"), ("  memo: inputs\n", "mine"), ("  refresh: true\n", "Hi Bob")],
)
def test_a_value_typed_over_a_computed_one(serve, setting, expected):
    send, reviewer = serve(compute=GREET + setting)
    _open(send, "b")
    send("/field/note", "post", data={"index": "b", "_referia_scope": "panel", "note": "mine"})
    assert _notes(reviewer)[1] == "mine"
    _open(send, "a")
    _open(send, "b")
    assert _notes(reviewer)[1] == expected


def test_a_value_filled_on_opening_is_unsaved_until_the_next_save(serve):
    send, reviewer = serve()
    assert not reviewer().has_unsaved_changes()
    _open(send, "b")
    assert reviewer().has_unsaved_changes()
    reviewer().save_flows()
    assert not reviewer().has_unsaved_changes()


def test_a_pre_compute_that_raises_still_shows_the_record(serve, monkeypatch, caplog):
    from referia.assess.data import CustomDataFrame

    send, reviewer = serve()

    def fail(self):
        raise RuntimeError("do not show this")

    monkeypatch.setattr(CustomDataFrame, "compute_pre", fail)
    html = _open(send, "b")
    assert "Hi Bob" in html and "do not show this" not in html
    assert reviewer().get_index() == "b"
    assert "Selecting index b failed during precompute" in caplog.text
