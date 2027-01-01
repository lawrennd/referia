"""How each type of record document is served (CIP-0047, step 1)."""
import mimetypes
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from referia.web.app import create_app
from referia.util.file_types import FILE_TYPES, UNKNOWN_TYPE, file_type, has_pdf_marker
from test_web_routes import _build_mock_reviewer

PDF = b"%PDF-1.4\n%%EOF\n"
KINDS = ["localpdf", "editpdf", "redactpdf"]


def _get(tmp_path, url, doc=None):
    reviewer = _build_mock_reviewer()
    reviewer._directory = str(tmp_path)
    reviewer.get_record_document.return_value = doc
    reviewer.allowed_roots_for_document.return_value = [tmp_path]
    with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
        app = create_app(user_file="_referia.yml", directory=str(tmp_path))
        with TestClient(app) as client:
            return client.get(url)


def _serve(tmp_path, name, content=PDF, kind="localpdf"):
    doc = tmp_path / name
    doc.write_bytes(content)
    return _get(tmp_path, f"/record-document/{kind}/0", doc)


@pytest.mark.parametrize(
    "name, media_type, in_panel",
    [
        ("a.pdf", "application/pdf", True),
        ("a.png", "image/png", True),
        ("a.jpg", "image/jpeg", True),
        ("a.jpeg", "image/jpeg", True),
        ("a.gif", "image/gif", True),
        ("a.webp", "image/webp", True),
        ("a.html", "text/html", True),
        ("a.htm", "text/html", True),
        ("a.xhtml", "application/xhtml+xml", True),
        ("a.svg", "image/svg+xml", True),
        ("a.txt", "text/plain", True),
        ("a.md", "text/plain", True),
        ("a.markdown", "text/plain", True),
        ("a.csv", "text/plain", True),
        ("a.mp4", "video/mp4", False),
        (
            "a.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            False,
        ),
        ("a.ipynb", "application/x-ipynb+json", False),
    ],
)
def test_type_of_each_extension(name, media_type, in_panel):
    for spelling in (name, name.upper()):
        found = file_type(spelling)
        assert found.media_type == media_type
        assert found.in_panel is in_panel


@pytest.mark.parametrize("name", ["a.xyz", "a.xml", "a", ".pdf", "a.pdf.exe", "a.html.gz"])
def test_unknown_type_is_a_download(name):
    assert file_type(name) is UNKNOWN_TYPE
    assert UNKNOWN_TYPE.media_type == "application/octet-stream"
    assert UNKNOWN_TYPE.in_panel is False


def test_types_do_not_depend_on_the_computer(monkeypatch):
    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("text/html", None))
    assert file_type("a.png").media_type == "image/png"
    assert file_type("a.xyz") is UNKNOWN_TYPE


@pytest.mark.parametrize("suffix", sorted(FILE_TYPES))
def test_every_type_is_served_as_the_table_says(tmp_path, suffix):
    expected = FILE_TYPES[suffix]
    response = _serve(tmp_path, "a" + suffix)
    assert response.status_code == 200
    content_type = response.headers["content-type"]
    assert content_type.split(";")[0] == expected.media_type
    if expected.media_type == "text/plain":
        assert "charset=utf-8" in content_type
    disposition = response.headers.get("content-disposition", "")
    assert disposition.startswith("attachment") is not expected.in_panel
    assert response.headers["x-content-type-options"] == "nosniff"
    sandboxed = response.headers.get("content-security-policy") == "sandbox"
    assert sandboxed is (expected.media_type != "application/pdf")


def test_unknown_type_is_served_as_an_attachment(tmp_path):
    response = _serve(tmp_path, "a.xyz")
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["content-security-policy"] == "sandbox"


@pytest.mark.parametrize(
    "content, expected",
    [
        (PDF, True),
        (b"\xef\xbb\xbf\n" + PDF, True),
        (b"x" * 1019 + b"%PDF-", True),
        (b"x" * 1020 + b"%PDF-", False),
        (b"<html></html>", False),
        (b"", False),
    ],
)
def test_has_pdf_marker(tmp_path, content, expected):
    path = tmp_path / "a.pdf"
    path.write_bytes(content)
    assert has_pdf_marker(path) is expected


@pytest.mark.parametrize("kind", KINDS)
def test_false_pdf_gives_a_message(tmp_path, kind):
    response = _serve(tmp_path, "a.pdf", b"<script>1</script>", kind=kind)
    assert response.status_code == 415
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "not a PDF" in response.text
    assert "<script>" not in response.text
    assert str(tmp_path) not in response.text


def test_folder_is_not_found(tmp_path):
    folder = tmp_path / "a.pdf"
    folder.mkdir()
    assert _get(tmp_path, "/record-document/localpdf/0", folder).status_code == 404


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root can read any file"
)
@pytest.mark.parametrize("name", ["a.pdf", "a.html"])
def test_unreadable_file_is_not_an_error_page(tmp_path, name):
    doc = tmp_path / name
    doc.write_bytes(PDF)
    doc.chmod(0)
    try:
        response = _get(tmp_path, "/record-document/localpdf/0", doc)
    finally:
        doc.chmod(0o600)
    assert response.status_code == 404


@pytest.mark.parametrize("name", ["letter.docx", "letter.md", "letter.pdf", "letter.xyz"])
def test_generated_document_stays_an_attachment(tmp_path, name):
    Path(tmp_path / name).write_bytes(b"not checked")
    response = _get(tmp_path, f"/document/{name}")
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["content-type"].split(";")[0] == file_type(name).media_type
