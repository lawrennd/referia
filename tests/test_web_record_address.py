"""Web writes reach the record shown on the page that made them.

Bug 2026-12-26_web-writes-use-shared-cursor (CIP-0035 Phase 1): the server
keeps one current record per review, shared by every tab. A side-by-side page
did not say which record it showed, so an edit went to whichever record was
opened last.
"""

import json
import textwrap
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from referia.web.app import create_app
from referia.web.routes import _needs_record

_VOID = {"br", "hr", "img", "input", "link", "meta", "source", "wbr"}


class _Controls(HTMLParser):
    """Collect each ``hx-post`` control with the ``hx-vals`` HTMX would send.

    HTMX merges ``hx-vals`` from ancestors, and the nearest element wins.
    """

    def __init__(self):
        super().__init__()
        self._stack = []
        self.posts = []
        self.ids = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        own = json.loads(attrs.get("hx-vals") or "{}")
        inherited = self._stack[-1][1] if self._stack else {}
        vals = {**inherited, **own}
        if "hx-post" in attrs:
            self.posts.append((attrs["hx-post"], vals))
        if tag not in _VOID:
            self._stack.append((tag, vals))

    def handle_endtag(self, tag):
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                return


def _controls(html: str) -> _Controls:
    parser = _Controls()
    parser.feed(html)
    return parser


def _write_review(root: Path, extra: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "input.csv").write_text("Name,title\n1,Alpha\n2,Beta\n3,Gamma\n", encoding="utf-8")
    (root / "output.csv").write_text(
        "Name,comment,note\n1,first,n1\n2,second,n2\n3,third,n3\n", encoding="utf-8"
    )
    (root / "_referia.yml").write_text(
        textwrap.dedent(
            """\
            input:
              type: csv
              filename: input.csv
              index: Name
            output:
              type: csv
              filename: output.csv
              index: Name
              columns:
                - comment
                - note
            review:
              - type: Text
                field: comment
              - type: Text
                field: note
            """
        )
        + extra,
        encoding="utf-8",
    )
    return root


def _serve(tmp_path, mode, extra=""):
    """Return ``(app, prefix, reviewer)`` for single-config or root-server mode."""
    if mode == "single":
        directory = _write_review(tmp_path, extra)
        app = create_app("_referia.yml", str(directory))
        return app, "", lambda: app.state.reviewer
    _write_review(tmp_path / "study", extra)
    app = create_app(root=str(tmp_path))
    return app, "/study", lambda: next(iter(app.state.reviewer_cache.values()))[1]


@pytest.fixture(params=["single", "root"])
def mode(request):
    return request.param


@pytest.fixture
def site(mode, tmp_path):
    """``(client, prefix, reviewer)`` in each serving mode."""
    app, prefix, reviewer = _serve(tmp_path, mode)
    with TestClient(app) as client:
        yield client, prefix, reviewer


def _open(client, prefix, index):
    response = client.get(f"{prefix}/record", params={"index": index})
    assert response.status_code == 200
    return _controls(response.text)


def _send(client, prefix, page, path, **values):
    """Post to *path* as the control on *page* would."""
    vals = next(v for p, v in page.posts if p == path)
    return client.post(f"{prefix}{path}", data={**vals, **values})


def _column(reviewer, column):
    frame = reviewer()._data
    return [str(frame.at[i, column]) for i in frame.index]


def test_edit_reaches_the_record_on_its_own_page(site):
    client, prefix, reviewer = site
    tab_a = _open(client, prefix, "1")
    _open(client, prefix, "2")

    response = _send(client, prefix, tab_a, "/field/comment", comment="from tab A")

    assert "Updated" in response.text
    assert _column(reviewer, "comment") == ["from tab A", "second", "third"]


def test_edits_from_two_tabs_do_not_mix(site):
    client, prefix, reviewer = site
    tab_a = _open(client, prefix, "1")
    tab_b = _open(client, prefix, "3")

    _send(client, prefix, tab_a, "/field/comment", comment="A1")
    _send(client, prefix, tab_b, "/field/comment", comment="B1")
    _send(client, prefix, tab_a, "/field/note", note="A2")
    client.post(f"{prefix}/save")

    assert _column(reviewer, "comment") == ["A1", "second", "B1"]
    assert _column(reviewer, "note") == ["A2", "n2", "n3"]


def test_write_without_a_record_is_refused(site):
    client, prefix, reviewer = site
    _open(client, prefix, "2")

    response = client.post(f"{prefix}/field/comment", data={"comment": "lost"})

    assert "status-error" in response.text
    assert "Updated" not in response.text
    assert _column(reviewer, "comment") == ["first", "second", "third"]


def test_write_to_an_unknown_record_is_refused(site):
    client, prefix, reviewer = site
    _open(client, prefix, "2")

    response = client.post(
        f"{prefix}/field/comment", data={"comment": "lost", "index": "99"}
    )

    assert "status-error" in response.text
    assert _column(reviewer, "comment") == ["first", "second", "third"]


def test_side_by_side_widget_ids_have_no_record_suffix(site):
    client, prefix, _ = site
    page = _open(client, prefix, "2")

    assert "widget-comment" in page.ids
    assert not [i for i in page.ids if i.startswith("widget-comment-")]


def test_record_selector_and_save_do_not_send_the_page_record(site):
    """The selector sends its own ``index``; an inherited one would override it."""
    client, prefix, _ = site
    html = client.get(f"{prefix}/record", params={"index": "2"}).text
    vals = {path: v for path, v in _controls(html).posts}

    assert "index" not in vals["/save"]
    selector = html[html.index("<select "):html.index("</select>")]
    assert "hx-vals" not in selector
    assert html.index("</select>") < html.index("hx-vals")


ACTIONS = """\
  - type: PopulateButton
    args:
      description: Fill
      target: note
      compute:
        field: note
        function: today
        refresh: true
"""


@pytest.fixture
def actions(mode, tmp_path, monkeypatch):
    """A site with populate, document, edit-pdf and redact-pdf controls.

    The reviewer methods behind the actions are replaced by recorders, so the
    test sees which record each action ran on.
    """
    from referia.assess.web_review import WebReviewer

    ran = []

    def record(name, result):
        def method(self, *args, **kwargs):
            ran.append((name, str(self.get_index())))
            return result(self) if callable(result) else result

        return method

    monkeypatch.setattr(WebReviewer, "run_populate", record("populate", None))
    monkeypatch.setattr(
        WebReviewer, "generate_document", record("generate", {"type": "docx"})
    )
    monkeypatch.setattr(
        WebReviewer, "ensure_edit_pdf", record("edit-pdf", lambda self: tmp_path / "a.pdf")
    )
    monkeypatch.setattr(
        WebReviewer,
        "ensure_redact_pdf",
        record("redact-pdf", lambda self: (tmp_path / "a.pdf", {"matches": 0})),
    )
    monkeypatch.setattr(
        WebReviewer,
        "list_pdf_entries",
        lambda self: [
            {"kind": kind, "n": 0, "label": kind, "exists": False}
            for kind in ("editpdf", "redactpdf")
        ],
    )
    monkeypatch.setattr(
        WebReviewer,
        "list_document_entries",
        lambda self, section="documents": [
            {"n": 0, "label": section, "summary": section == "summary_documents"}
        ],
    )
    app, prefix, _ = _serve(tmp_path, mode, ACTIONS)
    with TestClient(app) as client:
        yield client, prefix, ran


@pytest.mark.parametrize(
    "path, name",
    [
        ("/populate/note", "populate"),
        ("/generate-document/0", "generate"),
        ("/edit-pdf/0", "edit-pdf"),
        ("/redact-pdf/0", "redact-pdf"),
    ],
)
class TestRecordActions:
    def test_action_runs_on_the_record_of_its_page(self, actions, path, name):
        client, prefix, ran = actions
        tab_a = _open(client, prefix, "1")
        _open(client, prefix, "2")

        response = _send(client, prefix, tab_a, path)

        assert "status-error" not in response.text
        assert ran == [(name, "1")]

    def test_action_without_a_record_is_refused(self, actions, path, name):
        client, prefix, ran = actions
        _open(client, prefix, "2")

        response = client.post(f"{prefix}{path}")

        assert "status-error" in response.text
        assert ran == []


PARAMETERS = """\
  - type: Text
    field: threshold
parameters:
  type: yaml
  filename: parameters.yml
  index: index
  select: p
  columns:
    - threshold
"""


def test_parameter_write_needs_no_record(mode, tmp_path):
    study = tmp_path if mode == "single" else tmp_path / "study"
    study.mkdir(exist_ok=True)
    (study / "parameters.yml").write_text("- index: p\n  threshold: low\n", encoding="utf-8")
    app, prefix, reviewer = _serve(tmp_path, mode, PARAMETERS)
    with TestClient(app) as client:
        _open(client, prefix, "2")
        response = client.post(f"{prefix}/field/threshold", data={"threshold": "high"})

        assert "Updated" in response.text
        assert reviewer().get_value("threshold") == "high"


def test_singleton_output_write_needs_no_record():
    reviewer = SimpleNamespace(
        get_index=lambda: "p0",
        _data=SimpleNamespace(
            _d={"output": pd.Series({"k": 10}, name="corpus")},
            isparameter=lambda column: False,
        ),
    )
    assert _needs_record(reviewer, "k") is False

    reviewer._data._d = {"output": pd.DataFrame({"k": [10]}, index=["p0"])}
    assert _needs_record(reviewer, "k") is True


def test_same_record_write_keeps_the_open_row(site):
    """Posting for the record already open must not run its hooks again."""
    client, prefix, reviewer = site
    page = _open(client, prefix, "2")
    calls = []
    data = reviewer()._data
    original = data.set_index
    data.set_index = lambda value: (calls.append(value), original(value))[1]
    try:
        _send(client, prefix, page, "/field/comment", comment="again")
    finally:
        del data.set_index

    assert calls == []


def test_plotly_click_sends_the_record_shown_when_clicked():
    root = Path(__file__).resolve().parent.parent
    source = root / "referia/web/templates/base.html"
    script = source.read_text(encoding="utf-8")

    assert 'closest("[data-record-index]")' in script
    assert "vals.index = record" in script
