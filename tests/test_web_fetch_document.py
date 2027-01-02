"""A ``localpdf`` file that is not on disk is fetched when its box is opened."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from referia.assess.web_review import WebReviewer
from referia.web.app import create_app
from referia.web.render import (
    listing_row_document_oob,
    render_document_panel,
    render_fetched_document,
    render_inline_listing,
)
from test_web_routes import _build_mock_reviewer

_ON_DISK = {"kind": "localpdf", "n": 0, "label": "PDF A", "exists": True}
_TO_FETCH = {"kind": "localpdf", "n": 1, "label": "PDF B", "exists": False, "fetch": True}
_ABSENT = {"kind": "localpdf", "n": 2, "label": "PDF C", "exists": False}


class TestRender:
    def test_listing_has_a_box_for_each_file_it_can_show(self):
        html = render_inline_listing(
            [{"index": "a b", "data": {"title": "A"}, "pdfs": [_ON_DISK, _TO_FETCH, _ABSENT]}],
            [],
        )
        assert html.count('<details class="entry-detail pdf-entry">') == 2
        assert "PDF C" not in html
        # The request is inert until the page script copies it out on opening.
        held = html.split('hx-post="/fetch-document/localpdf/1"')[0]
        assert held.rfind("<template") > held.rfind("</template>")
        assert "{&quot;index&quot;: &quot;a b&quot;}" in html

    def test_document_panel_fetches_instead_of_reporting_missing(self):
        html = render_document_panel([_TO_FETCH, _ABSENT], [], current_index="alice")
        assert "/fetch-document/localpdf/1" in html
        assert "File not found for PDF B" not in html
        assert "File not found for PDF C" in html

    def test_oob_swaps_have_the_ids_of_the_listing(self):
        entries = [_ON_DISK, _TO_FETCH, _ABSENT]
        html = render_inline_listing([{"index": "a", "data": {}, "pdfs": entries}], [])
        parts = listing_row_document_oob(entries, {}, "a", "/study")
        assert len(parts) == 3
        for n, part in enumerate(parts):
            assert part.startswith(f'<div class="row-document" id="row-document-a-localpdf-{n}" hx-swap-oob="true">')
            assert f'id="row-document-a-localpdf-{n}"' in html
        assert 'src="/study/record-document/localpdf/0?index=a"' in parts[0]

    def test_failure_reason_is_escaped_and_can_be_retried(self):
        html = render_fetched_document("localpdf", 1, "PDF B", "a", ok=False, note="<b>404</b>")
        assert "&lt;b&gt;404&lt;/b&gt;" in html and "<b>" not in html
        assert "Try again" in html and 'hx-post="/fetch-document/localpdf/1"' in html


class _Compute:
    """Stands in for the compute engine; records the entry and runs *action*."""

    def __init__(self, action):
        self.action, self.entries = action, []

    def plan(self, data, entry):
        self.entries.append(entry)
        return entry

    def call(self, plan):
        try:
            return SimpleNamespace(ok=True, value=self.action(), error=None)
        except Exception as exc:
            return SimpleNamespace(ok=False, value=None, error=exc)


class TestReviewer:
    @staticmethod
    def _reviewer(tmp_path, action, *, name="a.pdf", fetch=True):
        reviewer = object.__new__(WebReviewer)
        reviewer._directory = str(tmp_path)
        view = {"field": "pdf", "name": "PDF"}
        if fetch:
            view["fetch"] = {"function": "fetch_pdf", "row_args": {}}
        reviewer._interface_section = lambda kind: [view] if kind == "localpdf" else []
        reviewer.get_record_document = lambda kind, n: tmp_path / name if name else None
        reviewer._data = SimpleNamespace(_compute=_Compute(action))
        return reviewer

    def test_entry_is_fetchable_only_when_missing_and_declared(self, tmp_path):
        assert self._reviewer(tmp_path, None).list_pdf_entries()[0]["fetch"] is True
        assert "fetch" not in self._reviewer(tmp_path, None, fetch=False).list_pdf_entries()[0]
        assert "fetch" not in self._reviewer(tmp_path, None, name="").list_pdf_entries()[0]
        (tmp_path / "a.pdf").write_bytes(b"%PDF")
        assert "fetch" not in self._reviewer(tmp_path, None).list_pdf_entries()[0]

    def test_fetch_runs_once(self, tmp_path):
        reviewer = self._reviewer(tmp_path, lambda: (tmp_path / "a.pdf").write_bytes(b"%PDF"))
        assert reviewer.fetch_record_document("localpdf", 0) == (True, "")
        assert reviewer.fetch_record_document("localpdf", 0) == (True, "")
        assert len(reviewer._data._compute.entries) == 1

    def test_reason_comes_from_the_function(self, tmp_path):
        reviewer = self._reviewer(tmp_path, lambda: {"problem": "HTTP 404"})
        assert reviewer.fetch_record_document("localpdf", 0) == (False, "HTTP 404")

    def test_error_in_the_function_is_raised(self, tmp_path):
        def fail():
            raise OSError("disk full")

        with pytest.raises(OSError, match="disk full"):
            self._reviewer(tmp_path, fail).fetch_record_document("localpdf", 0)

    def test_nothing_runs_without_a_fetch_block(self, tmp_path):
        reviewer = self._reviewer(tmp_path, None, fetch=False)
        assert reviewer.fetch_record_document("localpdf", 0)[0] is False
        assert reviewer._data._compute.entries == []


class TestRoute:
    @staticmethod
    def _post(reviewer, path="/fetch-document/localpdf/0", data=None):
        with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
            app = create_app(user_file="_referia.yml", directory="/tmp")
            with TestClient(app) as client:
                return client.post(path, data={"index": "alice"} if data is None else data)

    def test_success_returns_the_frame(self):
        reviewer = _build_mock_reviewer()
        reviewer.list_pdf_entries.return_value = [dict(_ON_DISK)]
        reviewer.fetch_record_document.return_value = (True, "")
        text = self._post(reviewer).text
        assert '<iframe class="pdf-frame" src="/record-document/localpdf/0?index=' in text
        assert "<template" not in text

    def test_error_detail_stays_in_the_log(self):
        reviewer = _build_mock_reviewer()
        reviewer.list_pdf_entries.return_value = [dict(_ON_DISK)]
        reviewer.fetch_record_document.side_effect = OSError("/secret/path")
        response = self._post(reviewer)
        assert response.status_code == 200
        assert "see server log" in response.text and "/secret/path" not in response.text

    def test_other_kinds_are_refused(self):
        reviewer = _build_mock_reviewer()
        assert self._post(reviewer, "/fetch-document/editpdf/0").status_code == 404
        reviewer.fetch_record_document.assert_not_called()

    def test_batch_populate_redraws_the_boxes_of_its_rows(self):
        from referia.web.routes import _listing_row_oob_parts

        reviewer = _build_mock_reviewer()
        reviewer.get_review_specs.return_value = []
        reviewer.list_pdf_entries.return_value = [dict(_ON_DISK)]
        parts = _listing_row_oob_parts(reviewer, ["a", "b"], "/study")
        assert [p.split('"')[3] for p in parts] == ["row-document-a-localpdf-0", "row-document-b-localpdf-0"]
