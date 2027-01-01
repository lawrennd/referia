"""``localpdf`` warns about files that are not PDFs (CIP-0047, step 4)."""
from unittest.mock import patch

import pytest

from referia.check import scan_configs
from referia.web.render import render_document_panel, render_inline_listing
from test_web_reviewer import _build_reviewer

MESSAGE = "This is not a PDF. Use localfile for it: localpdf will stop showing it in a later release."


def _reviewer(tmp_path, kind, name, *, create=True, views=None, **values):
    if create:
        (tmp_path / name).write_bytes(b"x")
    values.setdefault("Report", name)
    reviewer, _, _ = _build_reviewer(
        col_vals=values, extra={kind: views or [{"field": "Report", "name": "report"}]}
    )
    reviewer._directory = str(tmp_path)
    return reviewer


def _warnings(reviewer, times=1):
    with patch("referia.assess.web_review.log.warning") as warning:
        for _ in range(times):
            entries = reviewer.list_pdf_entries()
    return entries, [" ".join(map(str, c.args)) for c in warning.call_args_list]


@pytest.mark.parametrize("name", ["a.html", "a.docx", "a.xyz", "a"])
def test_other_file_is_marked_and_logged_once(tmp_path, name):
    entries, logged = _warnings(_reviewer(tmp_path, "localpdf", name), times=3)
    assert entries[0]["use_localfile"] is True
    assert entries[0]["exists"] is True
    assert len(logged) == 1
    assert "localfile" in logged[0] and "report" in logged[0]


def test_each_entry_is_logged(tmp_path):
    views = [{"field": "Report", "name": "one"}, {"field": "Report", "name": "two"}]
    _, logged = _warnings(_reviewer(tmp_path, "localpdf", "a.html", views=views), times=2)
    assert len(logged) == 2
    assert "one" in logged[0] and "two" in logged[1]


@pytest.mark.parametrize(
    "kind, name, create",
    [
        ("localpdf", "a.pdf", True),
        ("localpdf", "a.PDF", True),
        ("localpdf", "gone.html", False),
        ("localpdf", None, False),
        ("localfile", "a.html", True),
        ("localdocx", "a.docx", True),
    ],
)
def test_no_warning(tmp_path, kind, name, create):
    entries, logged = _warnings(_reviewer(tmp_path, kind, name, create=create))
    assert "use_localfile" not in entries[0]
    assert logged == []


@pytest.mark.parametrize("in_panel", [True, False])
@pytest.mark.parametrize("marked", [True, False])
def test_page_shows_the_message_and_the_file(in_panel, marked):
    entry = {"kind": "localpdf", "n": 0, "label": "report", "exists": True, "in_panel": in_panel}
    if marked:
        entry["use_localfile"] = True
    panel = render_document_panel([entry], [])
    row = render_inline_listing([{"index": "r", "data": {"title": "A"}, "pdfs": [entry]}], [])
    for html in (panel, row):
        assert (MESSAGE in html) is marked
        assert "/record-document/localpdf/0" in html


@pytest.mark.parametrize(
    "section, warned",
    [
        ("\n- file: notes.html", ["notes.html"]),
        ("\n  file: notes.html", ["notes.html"]),
        ("\n- file: a.pdf\n- file: b.docx\n- file: c.txt", ["b.docx", "c.txt"]),
        ("\n- file: a.PDF", []),
        ("\n- field: Report", []),
        ("\n- liquid: '{{x}}.html'", []),
        ("", []),
        (" text", []),
    ],
)
def test_check_warns_about_fixed_files(tmp_path, section, warned):
    (tmp_path / "_referia.yml").write_text(
        f"referia_config_version: 2\ntitle: T\nlocalpdf:{section}\n"
    )
    (result,) = scan_configs(tmp_path)
    found = [w for w in result["warnings"] if "localpdf" in w]
    assert result["ok"] is True
    assert len(found) == len(warned)
    for message, name in zip(found, warned):
        assert name in message and "localfile" in message


def test_check_allows_other_files_in_localfile(tmp_path):
    (tmp_path / "_referia.yml").write_text(
        "referia_config_version: 2\ntitle: T\nlocalfile:\n- file: notes.html\n"
    )
    (result,) = scan_configs(tmp_path)
    assert result["warnings"] == []
