"""``localfile`` and the older local settings on web pages (CIP-0047, step 2)."""
from unittest.mock import patch

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.web_review import DOCUMENT_KINDS, LOCAL_FILE_KINDS
from referia.config.interface import Interface
from referia.web.app import create_app
from referia.web.render import render_document_panel, render_inline_listing
from test_web_reviewer import _build_reviewer
from test_web_routes import _build_mock_reviewer

NEW_KINDS = ["localfile", "localdocx", "localvideo", "localipynb"]


def _reviewer(tmp_path, extra, **values):
    reviewer, _, _ = _build_reviewer(col_vals=values, extra=extra)
    reviewer._directory = str(tmp_path)
    return reviewer


def _entry(**changes):
    return {"kind": "localfile", "n": 0, "label": "report", "exists": True,
            "in_panel": True, **changes}


def test_kinds():
    assert LOCAL_FILE_KINDS == ("localpdf", *NEW_KINDS)
    assert set(DOCUMENT_KINDS) == {"editpdf", "redactpdf", *LOCAL_FILE_KINDS}


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_entry_is_listed_and_resolved(tmp_path, kind):
    (tmp_path / "files").mkdir()
    doc = tmp_path / "files" / "report.html"
    doc.write_text("<p>hi</p>")
    reviewer = _reviewer(
        tmp_path,
        {kind: [{"directory": "files", "field": "Report", "name": "report"}]},
        Report="report.html",
    )
    assert reviewer.list_pdf_entries() == [_entry(kind=kind)]
    assert reviewer.get_record_document(kind, 0) == doc.resolve()
    assert doc.parent.resolve() in reviewer.allowed_roots_for_document(kind, 0)


def test_entry_can_be_a_single_mapping_with_a_fixed_file(tmp_path):
    (tmp_path / "notes.docx").write_bytes(b"x")
    reviewer = _reviewer(tmp_path, {"localfile": {"file": "notes.docx"}})
    assert reviewer.list_pdf_entries() == [_entry(label="notes.docx", in_panel=False)]


def test_missing_file_is_listed_as_missing(tmp_path):
    reviewer = _reviewer(tmp_path, {"localfile": [{"file": "gone.txt", "name": "gone"}]})
    assert reviewer.list_pdf_entries()[0]["exists"] is False


def test_order_sorts_across_kinds_and_numbers_stay_the_same(tmp_path):
    reviewer = _reviewer(
        tmp_path,
        {
            "localpdf": [{"file": "a.pdf", "name": "a", "order": 3}],
            "localfile": [
                {"file": "b.txt", "name": "b", "order": 2},
                {"file": "c.txt", "name": "c"},
            ],
            "localdocx": [{"file": "d.docx", "name": "d", "order": 1}],
        },
    )
    listed = [(e["label"], e["kind"], e["n"]) for e in reviewer.list_pdf_entries()]
    assert listed == [
        ("c", "localfile", 1), ("d", "localdocx", 0),
        ("b", "localfile", 0), ("a", "localpdf", 0),
    ]


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_columns_that_refresh_the_panel(tmp_path, kind):
    reviewer = _reviewer(
        tmp_path, {kind: [{"field": "Report", "visible_if": "Show"}]}, Report="a", Show=True
    )
    assert reviewer.pdf_entry_columns() == {"Report", "Show"}
    assert reviewer.list_pdf_entries()[0]["visible_if"] == "Show"


def test_listing_does_not_read_the_files(tmp_path):
    """Reading a file in a cloud folder downloads it."""
    (tmp_path / "a.pdf").write_bytes(b"not a pdf")
    reviewer = _reviewer(tmp_path, {"localfile": [{"file": "a.pdf"}]})
    with patch("builtins.open", side_effect=AssertionError("file was read")):
        assert reviewer.list_pdf_entries()[0]["in_panel"] is True


def test_localdirectory_is_logged_once(tmp_path):
    reviewer = _reviewer(tmp_path, {"localdirectory": [{"file": "folder"}]})
    with patch("referia.assess.web_review.log.warning") as warning:
        assert reviewer.list_pdf_entries() == []
        assert reviewer.list_pdf_entries() == []
    messages = [c.args[0] for c in warning.call_args_list]
    assert len(messages) == 1
    assert "localdirectory" in messages[0]


@pytest.mark.parametrize("kind", ["localpdf", "localfile"])
def test_inherited_like_localpdf(tmp_path, kind):
    (tmp_path / "child").mkdir()
    parent = {"title": "P", kind: [{"file": "a.html"}]}
    child = {"title": "C", "inherit": {"directory": ".."}}
    (tmp_path / "_referia.yml").write_text(yaml.safe_dump(parent))
    (tmp_path / "child" / "_referia.yml").write_text(yaml.safe_dump(child))
    interface = Interface.from_file(
        user_file="_referia.yml", directory=str(tmp_path / "child")
    )
    assert kind in interface
    assert interface[kind] == [{"file": "a.html"}]


class TestPanel:
    def test_shown_in_a_held_frame(self):
        html = render_document_panel([_entry()], [], prefix="/s", current_index="a b")
        assert '<template class="pdf-frame-template"><iframe' in html
        assert 'src="/s/record-document/localfile/0?index=a%20b"' in html
        assert "Open in a new tab" in html

    def test_download_has_a_link_and_no_frame(self):
        html = render_document_panel([_entry(in_panel=False)], [], current_index="a")
        assert "<iframe" not in html
        assert 'href="/record-document/localfile/0?index=a"' in html
        assert "Download report" in html
        assert "Open in a new tab" not in html

    def test_missing_file_message_suits_any_type(self):
        html = render_document_panel([_entry(exists=False)], [])
        assert "File not found for report." in html
        assert "PDF" not in html
        assert "<iframe" not in html and "href" not in html

    def test_label_is_escaped(self):
        html = render_document_panel([_entry(label="<b>x", in_panel=False)], [])
        assert "<b>" not in html


def test_inline_list_shows_frames_and_downloads():
    row = {"index": "r1", "data": {"title": "A"},
           "pdfs": [_entry(), _entry(n=1, label="notes", in_panel=False)]}
    html = render_inline_listing([row], [], document_prefix="/s")
    assert html.count("<iframe") == 1
    assert 'href="/s/record-document/localfile/1?index=r1"' in html
    assert "Download notes" in html


@pytest.mark.parametrize("root_mode", [False, True])
@pytest.mark.parametrize("kind", NEW_KINDS)
def test_served_and_limited_to_allowed_folders(tmp_path, kind, root_mode):
    root = tmp_path / "root"
    (root / "study").mkdir(parents=True)
    (root / "study" / "_referia.yml").write_text("title: S\n")
    inside = root / "study" / "a.html"
    outside = tmp_path / "outside.html"
    for doc in (inside, outside):
        doc.write_text("<p>hi</p>")
    reviewer = _build_mock_reviewer()
    reviewer._directory = str(root / "study")
    reviewer.allowed_roots_for_document.return_value = [root / "study"]
    with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
        if root_mode:
            app, prefix = create_app(root=str(root)), "/study"
        else:
            app = create_app(user_file="_referia.yml", directory=str(root / "study"))
            prefix = ""
        with TestClient(app) as client:
            reviewer.get_record_document.return_value = inside
            good = client.get(f"{prefix}/record-document/{kind}/0")
            reviewer.get_record_document.return_value = outside
            bad = client.get(f"{prefix}/record-document/{kind}/0")
            folder = client.get(f"{prefix}/record-document/localdirectory/0")
    assert good.status_code == 200
    assert good.headers["content-security-policy"] == "sandbox"
    assert bad.status_code == 403
    assert folder.status_code == 404
