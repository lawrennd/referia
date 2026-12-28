"""The top-level ``compute:`` runs for each record that is opened.

Bug 2026-12-28_top-level-compute-first-record-only: it ran at load, for the first
record only, so every other record in a side-by-side review kept blank values.
"""

import textwrap
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from referia.web.app import create_app

WARNING = "Some values could not be worked out. See server log."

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

        send.first_page = send("/")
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
    assert WARNING in html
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
    assert WARNING in html
    assert reviewer().get_index() == "b"
    assert "Selecting index b failed during precompute" in caplog.text


GREET_FAILS = """\
compute:
- field: note
  function: render_liquid
  on_error: empty
  args:
    template: "x"
  row_args:
    who: no_such_column
"""
# Fails for record b only, whose number is not a number.
ONLY_B_FAILS = """\
  - type: precompute
    specifications:
    - field: comment
      function: render_liquid
      on_error: empty
      args:
        template: "{{ n }}"
      row_args:
        n: number
      arg_types:
        n: int
"""


def _numbers(root: Path) -> None:
    for path in root.rglob("input.csv"):
        path.write_text(
            "Name,title,keep,number\na,Ann,true,1\nb,Bob,true,x\nc,Cat,false,3\n",
            encoding="utf-8",
        )


@pytest.fixture
def one_fails(serve, tmp_path, monkeypatch):
    """Serve a review whose pre-compute fails for record b only."""
    write = _write_review

    def write_numbers(root, **kwargs):
        write(root, **kwargs)
        _numbers(root)
        return root

    monkeypatch.setitem(globals(), "_write_review", write_numbers)

    def start(extra="", compute=GREET):
        return serve(compute=ONLY_B_FAILS + compute, extra=extra)

    return start


@pytest.mark.parametrize("compute", [PRECOMPUTE_THAT_FAILS + GREET, GREET_FAILS])
def test_a_compute_that_fails_gives_a_warning(serve, compute):
    send, _ = serve(compute=compute)
    assert WARNING in _open(send, "b")


@pytest.mark.parametrize("compute", [PRECOMPUTE_THAT_FAILS + GREET, GREET_FAILS])
def test_a_page_warns_about_the_record_it_loads_with(serve, compute):
    send, _ = serve(compute=compute)
    assert WARNING in send.first_page
    # The style sheet hides the bar without this class.
    assert 'class="status-bar visible"' in send.first_page


def test_a_page_address_that_names_a_record_warns(one_fails):
    send, _ = one_fails()
    assert WARNING not in send.first_page
    assert 'class="status-bar visible"' not in send.first_page
    assert WARNING in send("/", params={"index": "b"})


def test_the_next_record_clears_the_warning(one_fails):
    send, _ = one_fails()
    assert WARNING in _open(send, "b")
    html = _open(send, "a")
    assert WARNING not in html
    assert 'id="status-bar"' in html


def test_a_list_that_visits_a_failing_record_does_not_warn_about_the_open_one(one_fails):
    send, reviewer = one_fails()
    reviewer().get_rows()
    assert WARNING not in _open(send, "a")
    # Its pre-compute has now run, and does not run again, but it did fail.
    assert WARNING in _open(send, "b")


def test_a_viewer_that_visits_other_records_does_not_hide_the_warning(one_fails, monkeypatch):
    send, reviewer = one_fails()
    specs = type(reviewer()).get_viewer_specs

    def visit(self, **kwargs):
        self.get_rows()
        return specs(self, **kwargs)

    monkeypatch.setattr(type(reviewer()), "get_viewer_specs", visit)
    assert WARNING in _open(send, "b")
    assert WARNING not in _open(send, "c")


FILTER = "filters:\n- field: title\n  type: contains\n"


def test_a_filter_that_moves_to_a_failing_record_warns(one_fails):
    send, reviewer = one_fails(extra=FILTER)
    html = send("/filters", "post", data={"filter__title__query": "Bob"})
    assert reviewer().get_index() == "b"
    assert WARNING in html
    html = send("/filters", "post", data={"filter__title__query": "Ann"})
    assert reviewer().get_index() == "a"
    assert WARNING not in html and 'id="status-bar"' in html


def test_a_reload_warns_as_well_as_saying_it_reloaded(serve):
    send, _ = serve(compute=GREET_FAILS)
    html = send("/reload", "post")
    assert "Reloaded" in html and WARNING in html


def test_an_inline_list_warns_about_any_record(one_fails):
    send, _ = one_fails(extra="display:\n  layout: inline_list\n" + FILTER)
    assert WARNING in send.first_page
    # Filtering leaves the bar alone: it may be showing the progress of a run.
    html = send("/filters", "post", data={"filter__title__query": "Bob"})
    assert 'id="status-bar"' not in html


def test_a_button_that_failed_is_not_blamed_on_the_next_record(serve):
    send, reviewer = serve()
    spec = {"function": "render_liquid", "field": "comment", "on_error": "empty"}
    spec["row_args"] = {"who": "no_such_column"}
    reviewer().run_populate({"compute": spec})
    assert WARNING not in _open(send, "b")
    assert WARNING not in _open(send, "a")


def test_a_pre_compute_that_raises_a_key_error_is_not_a_missing_record(serve, monkeypatch):
    from referia.assess.data import CustomDataFrame

    send, _ = serve()

    def fail(self):
        raise KeyError("no_such_column")

    monkeypatch.setattr(CustomDataFrame, "compute_pre", fail)
    assert WARNING in _open(send, "b")


def test_author_details_keep_their_own_warning():
    class Reviewer:
        def take_compute_failures(self):
            return ["render_liquid", "extract_paper_frontmatter"]

    from referia.web.routes import _compute_status_html

    assert "redaction terms were not filled" in _compute_status_html(Reviewer())


@pytest.mark.parametrize("column", ["comment", "title"])
def test_a_bulk_edit_and_clearing_filters_redraw_without_a_warning(serve, column):
    send, reviewer = serve(extra=FILTER)
    html = send(f"/field-bulk/{column}", "post", data={column: "same"})
    assert WARNING not in html
    assert WARNING not in send("/filters/clear", "post")


def test_a_record_opens_when_the_data_has_no_compute_object(serve):
    _, reviewer = serve(compute="")
    reviewer()._data._compute = None
    reviewer().set_index("b")
    assert reviewer().get_index() == "b"
    assert reviewer().take_compute_failures() == []
