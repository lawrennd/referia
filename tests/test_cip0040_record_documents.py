"""Document lookup that moved out of ``WebReviewer`` (CIP-0040, step 5)."""

from pathlib import Path
from unittest.mock import PropertyMock, patch

import pytest
import yaml

from referia.assess import record_documents
from referia.assess.web_review import WebReviewer
from test_web_reviewer import _build_reviewer


def _write_records(folder: Path, pdf: str) -> None:
    (folder / "papers.yml").write_text(yaml.safe_dump([{"Name": "a", "PDF": pdf}]))


def test_lookup_after_a_reload_reads_the_new_frame(tmp_path):
    config = {
        "referia_config_version": 1,
        "title": "Papers",
        "strict_columns": False,
        "allocation": {
            "type": "yaml",
            "filename": "papers.yml",
            "directory": ".",
            "index": "Name",
        },
        "localpdf": [{"field": "PDF", "directory": "files", "name": "paper"}],
        "urls": [{"url": "https://example.com/", "field": "PDF"}],
    }
    (tmp_path / "_referia.yml").write_text(yaml.safe_dump(config))
    _write_records(tmp_path, "old.pdf")
    reviewer = WebReviewer("_referia.yml", str(tmp_path))
    frame = reviewer._data
    files = tmp_path.resolve() / "files"
    assert reviewer.get_record_document("localpdf", 0) == files / "old.pdf"

    _write_records(tmp_path, "new.pdf")
    reviewer.load_flows(reload=True)

    assert reviewer._data is not frame
    assert reviewer.get_record_document("localpdf", 0) == files / "new.pdf"
    assert reviewer.list_url_entries()[0]["href"] == "https://example.com/new.pdf"


def test_lookup_keeps_no_state_between_calls():
    kept = [
        name
        for name, value in vars(record_documents).items()
        if isinstance(value, (dict, list, set)) and not name.startswith("__")
    ]
    assert kept == []


@pytest.mark.parametrize("kind", record_documents.LOCAL_FILE_KINDS)
def test_local_files_do_not_read_the_index(tmp_path, kind):
    """Reading it with no record chosen would choose one and run its computes."""
    reviewer, _, _ = _build_reviewer(extra={kind: [{"file": "a.pdf"}]})
    reviewer._directory = str(tmp_path)
    with patch.object(reviewer, "get_index", side_effect=AssertionError("was read")):
        found = reviewer.get_record_document(kind, 0)
        assert len(reviewer.list_pdf_entries()) == 1
    assert found == tmp_path.resolve() / "a.pdf"


@pytest.mark.parametrize("kind", ["editpdf", "redactpdf"])
def test_a_record_that_cannot_be_read_has_no_document(tmp_path, kind):
    view = {"file": "a.pdf", "sourcedirectory": ".", "storedirectory": "out"}
    reviewer, _, _ = _build_reviewer(extra={kind: [view]})
    reviewer._directory = str(tmp_path)
    with patch.object(reviewer, "get_index", side_effect=KeyError("no record")):
        assert reviewer.get_record_document(kind, 0) is None


def test_finding_a_document_does_not_build_the_system_object(tmp_path):
    view = {"file": "a.pdf", "sourcedirectory": ".", "storedirectory": "out"}
    reviewer, _, _ = _build_reviewer(extra={"editpdf": [view]})
    reviewer._directory = str(tmp_path)
    with patch.object(WebReviewer, "_system", new_callable=PropertyMock) as system:
        found = reviewer.get_record_document("editpdf", 0)
    assert found == tmp_path.resolve() / "a.pdf"
    system.assert_not_called()
