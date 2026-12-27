"""Field edits that feed a PDF entry re-render the document panel."""

from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from referia.web.app import create_app
from referia.web.render import render_document_panel
from referia.web.routes import _field_update_oob_parts
from test_web_reviewer import _build_reviewer
from test_web_routes import _build_mock_reviewer

# What a page showing one record sends with every post (CIP-0035).
_PANEL = {"index": "alice", "_referia_scope": "panel"}

_EDIT_ENTRY = {
    "kind": "editpdf", "n": 0, "label": "chapter", "exists": True, "pages": (3, 6),
}


def _post_field(reviewer, column, value):
    with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
        app = create_app(user_file="_referia.yml", directory="/tmp")
        with TestClient(app) as c:
            return c.post(f"/field/{column}", data={column: value, **_PANEL})


class TestFieldUpdateRefreshesDocumentPanel:
    def test_page_range_edit_swaps_panel_with_new_iframe_url(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"PDF", "FirstPage", "LastPage"}
        reviewer.list_pdf_entries.return_value = [dict(_EDIT_ENTRY)]
        response = _post_field(reviewer, "LastPage", "6")
        assert 'id="document-panel-slot" hx-swap-oob="innerHTML"' in response.text
        assert "/record-document/editpdf/0?index=alice&amp;pages=3-6" in response.text

    def test_unrelated_edit_leaves_panel_alone(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"LastPage"}
        reviewer.list_pdf_entries.return_value = [dict(_EDIT_ENTRY)]
        response = _post_field(reviewer, "Comment", "hello")
        assert "document-panel-slot" not in response.text

    def test_inline_list_layout_skips_panel(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"LastPage"}
        reviewer.get_display_layout.return_value = "inline_list"
        parts = _field_update_oob_parts(reviewer, "LastPage", data={})
        assert not any("document-panel-slot" in p for p in parts)

    def test_root_prefix_applied_to_iframe(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"LastPage"}
        reviewer.list_pdf_entries.return_value = [dict(_EDIT_ENTRY)]
        parts = _field_update_oob_parts(
            reviewer, "LastPage", data={}, record_index="bob", prefix="/theses/a"
        )
        panel = [p for p in parts if "document-panel-slot" in p]
        assert panel
        assert "/theses/a/record-document/editpdf/0?index=bob&amp;pages=3-6" in panel[0]

    def test_hidden_entry_swaps_in_empty_slot(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"HasChapter"}
        reviewer.list_pdf_entries.return_value = [
            dict(_EDIT_ENTRY, visible_if="HasChapter"),
        ]
        parts = _field_update_oob_parts(
            reviewer, "HasChapter", data={"HasChapter": False}
        )
        assert '<div id="document-panel-slot" hx-swap-oob="innerHTML"></div>' in parts

    def test_render_failure_is_logged_not_raised(self):
        reviewer = _build_mock_reviewer()
        reviewer.pdf_entry_columns.return_value = {"LastPage"}
        reviewer.list_pdf_entries.side_effect = RuntimeError("boom")
        parts = _field_update_oob_parts(reviewer, "LastPage", data={})
        assert not any("document-panel-slot" in p for p in parts)


class TestRenderDocumentPanelPagesToken:
    def test_pages_without_index_uses_question_mark(self):
        html = render_document_panel([dict(_EDIT_ENTRY)], [])
        assert 'src="/record-document/editpdf/0?pages=3-6"' in html
        assert 'id="document-panel"' in html

    def test_no_pages_no_token(self):
        entry = {"kind": "localpdf", "n": 0, "label": "thesis", "exists": True}
        html = render_document_panel([entry], [], current_index="alice")
        assert 'src="/record-document/localpdf/0?index=alice"' in html


class TestReviewerPdfEntryColumns:
    def test_collects_field_pages_and_visible_if(self, tmp_path):
        reviewer, _, _ = _build_reviewer(
            index_vals=["Alice"],
            col_vals={"App": "a.pdf", "F": 3, "L": 5, "Show": True, "Other": "x"},
            extra={
                "localpdf": [{"field": "App", "visible_if": "Show"}],
                "editpdf": [{
                    "field": "App",
                    "storedirectory": str(tmp_path),
                    "pages": {"first": "F", "last": "L"},
                    "visible_if": {"field": "Other", "not": True},
                }],
            },
        )
        assert reviewer.pdf_entry_columns() == {"App", "Show", "F", "L", "Other"}
        edit = [e for e in reviewer.list_pdf_entries() if e["kind"] == "editpdf"]
        assert edit[0]["pages"] == (3, 5)
