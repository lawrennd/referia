"""redactpdf interface key (CIP-0025 Phase A)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from referia.assess import record_documents
from test_web_reviewer import _build_reviewer

# What a page showing one record sends with every post (CIP-0035).
_PANEL = {"index": "alice", "_referia_scope": "panel"}


def _redact_setup(tmp_path, *, extra_view=None, col_vals=None, index_vals=None):
    config_dir = tmp_path / "review"
    source_dir = tmp_path / "files"
    store_dir = tmp_path / "pdfs"
    for d in (config_dir, source_dir, store_dir):
        d.mkdir()
    src = source_dir / "paper.pdf"
    src.write_bytes(b"%PDF-source%\n")
    view = {
        "sourcedirectory": "../files",
        "storedirectory": "../pdfs",
        "field": "LocalDocumentLink",
        "terms_field": "RedactTerms",
        "name": "redacted",
    }
    if extra_view:
        view.update(extra_view)
    reviewer, _, _ = _build_reviewer(
        index_vals=index_vals or ["Deep GPs"],
        col_vals=col_vals
        or {
            "LocalDocumentLink": "paper.pdf",
            "RedactTerms": "Alice Example",
        },
        extra={"redactpdf": [view]},
    )
    reviewer._directory = str(config_dir)
    return reviewer, src, store_dir


def _dest_of(reviewer, view):
    return record_documents.redactpdf_dest(
        reviewer._data, reviewer._directory, reviewer.get_index(), view, reviewer.get_value
    )


def test_redactpdf_resolve_missing_until_prepared(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert reviewer.get_record_document("redactpdf", 0) is None
    entries = reviewer.list_pdf_entries()
    assert entries[0]["kind"] == "redactpdf"
    assert entries[0]["exists"] is False


def test_redactpdf_auto_prepares_on_resolve_when_terms_present(tmp_path, monkeypatch):
    """Phase B convenience: auto/prepare builds the store copy on resolve."""
    reviewer, src, _ = _redact_setup(tmp_path, extra_view={"auto": True, "max_pages": 2})
    monkeypatch.chdir(tmp_path)
    before = src.read_bytes()
    calls = {"n": 0}

    def _fake_redact(source, dest, terms, **kwargs):
        calls["n"] += 1
        Path(dest).write_bytes(b"%PDF-auto%\n")
        assert terms[0]["value"] == "Alice Example"
        assert kwargs.get("max_pages") == 2
        return {"matches": 1, "warnings": [], "dest": str(dest)}

    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        dest = reviewer.get_record_document("redactpdf", 0)

    assert dest is not None
    assert dest.is_file()
    assert dest.read_bytes() == b"%PDF-auto%\n"
    assert src.read_bytes() == before
    assert calls["n"] == 1
    # Second resolve must not rebuild when the store copy already exists.
    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        again = reviewer.get_record_document("redactpdf", 0)
    assert again == dest
    assert calls["n"] == 1


def test_redactpdf_auto_skips_without_terms(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(
        tmp_path,
        col_vals={"LocalDocumentLink": "paper.pdf", "RedactTerms": ""},
        extra_view={"auto": True},
    )
    monkeypatch.chdir(tmp_path)

    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=AssertionError("must not redact without terms"),
        create=True,
    ):
        assert reviewer.get_record_document("redactpdf", 0) is None


@pytest.mark.parametrize(
    "flag",
    [
        {"auto": "true"},
        {"auto": "yes"},
        {"auto": 1},
        {"auto": "auto"},
        {"auto": "on_resolve"},
        {"prepare": True},
        {"prepare": "auto"},
        {"prepare": "on_resolve"},
    ],
)
def test_redactpdf_auto_prepare_flag_variants(tmp_path, monkeypatch, flag):
    """Cover truthy auto/prepare strings accepted by redactpdf_auto_prepare."""
    reviewer, _, _ = _redact_setup(tmp_path, extra_view=flag)
    monkeypatch.chdir(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    assert record_documents.redactpdf_auto_prepare(view) is True

    def _fake_redact(source, dest, terms, **kwargs):
        Path(dest).write_bytes(b"%PDF-flag%\n")
        return {"matches": 1, "warnings": [], "dest": str(dest)}

    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        assert reviewer.get_record_document("redactpdf", 0) is not None


def test_redactpdf_auto_prepare_rejects_unknown_flags(tmp_path):
    auto_prepare = record_documents.redactpdf_auto_prepare
    assert auto_prepare({"auto": "maybe", "prepare": "later"}) is False
    assert auto_prepare({}) is False
    reviewer, _, _ = _redact_setup(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    assert record_documents.redactpdf_auto_prepare(view) is False


def test_redactpdf_auto_returns_none_when_ensure_fails(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(tmp_path, extra_view={"auto": True})
    monkeypatch.chdir(tmp_path)

    with patch.object(
        record_documents, "ensure_redact_pdf", side_effect=RuntimeError("boom")
    ) as ensure:
        assert reviewer.get_record_document("redactpdf", 0) is None
    ensure.assert_called_once()


def test_redactpdf_auto_skips_non_dict_and_broken_dest_entries(
    tmp_path, monkeypatch
):
    """Match loop skips non-dicts and candidates whose dest lookup raises."""
    reviewer, _, _ = _redact_setup(tmp_path, extra_view={"auto": True})
    monkeypatch.chdir(tmp_path)
    good = reviewer._interface_section("redactpdf")[0]
    noisy = ["skip-me", {"field": "broken"}, good]

    real_dest = record_documents.redactpdf_dest

    def _dest(data, directory, index, view, get_value):
        if view is good:
            return real_dest(data, directory, index, view, get_value)
        raise ValueError("broken candidate")

    def _fake_redact(source, dest, terms, **kwargs):
        Path(dest).write_bytes(b"%PDF-skip%\n")
        return {"matches": 1, "warnings": [], "dest": str(dest)}

    with patch.object(reviewer, "_interface_section", return_value=noisy), patch.object(
        record_documents, "redactpdf_dest", side_effect=_dest
    ), patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        dest = reviewer.get_record_document("redactpdf", 2)
    assert dest is not None
    assert dest.read_bytes() == b"%PDF-skip%\n"


def test_redactpdf_auto_returns_none_when_index_unmatched(tmp_path, monkeypatch):
    """If no candidate dest matches, auto-prepare cannot pick an index."""
    reviewer, _, _ = _redact_setup(tmp_path, extra_view={"auto": True})
    monkeypatch.chdir(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    real_dest = _dest_of(reviewer, view)
    calls = {"n": 0}

    def _never_match(*_args):
        # First call is resolve's own dest lookup; later calls are the match loop.
        calls["n"] += 1
        if calls["n"] == 1:
            return real_dest
        return (real_dest[0].with_name("other.pdf"), real_dest[1])

    with patch.object(record_documents, "redactpdf_dest", side_effect=_never_match), patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=AssertionError("must not redact"),
        create=True,
    ):
        assert reviewer.get_record_document("redactpdf", 0) is None
    assert calls["n"] == 2


def test_ensure_redact_pdf_writes_store_not_source(tmp_path, monkeypatch):
    reviewer, src, _ = _redact_setup(
        tmp_path, extra_view={"max_pages": 2, "pages": [0]}
    )
    monkeypatch.chdir(tmp_path)
    before = src.read_bytes()

    def _fake_redact(source, dest, terms, **kwargs):
        Path(dest).write_bytes(b"%PDF-redacted%\n")
        assert Path(source).read_bytes() == before
        assert kwargs.get("max_pages") == 2
        assert kwargs.get("pages") == [0]
        assert terms[0]["value"] == "Alice Example"
        return {"matches": 1, "warnings": [], "dest": str(dest)}

    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        dest, result = reviewer.ensure_redact_pdf(0)

    assert dest.is_file()
    assert dest.read_bytes() == b"%PDF-redacted%\n"
    assert src.read_bytes() == before
    assert result["matches"] == 1
    assert reviewer.get_record_document("redactpdf", 0) == dest


def test_redact_terms_from_configured_list_and_dicts(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(
        tmp_path,
        col_vals={"LocalDocumentLink": "paper.pdf", "RedactTerms": ""},
        extra_view={
            "terms_field": "RedactTerms",
            "terms": [
                "Carol Config",
                {"value": "Dan Dict", "kind": "name", "match": "whole_word"},
                {"value": ""},
            ],
        },
    )
    monkeypatch.chdir(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    terms = record_documents.redact_terms_from_view(
        reviewer._data, view, reviewer.get_value
    )
    values = [t["value"] for t in terms]
    assert "Carol Config" in values
    assert "Dan Dict" in values


def test_redact_terms_from_terms_string(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(
        tmp_path,
        col_vals={"LocalDocumentLink": "paper.pdf"},
        extra_view={"terms": "Eve | Frank"},
    )
    view = reviewer._interface_section("redactpdf")[0]
    view.pop("terms_field", None)
    monkeypatch.chdir(tmp_path)
    terms = record_documents.redact_terms_from_view(
        reviewer._data, view, reviewer.get_value
    )
    assert [t["value"] for t in terms] == ["Eve", "Frank"]


def test_redactpdf_requires_directories(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    view.pop("sourcedirectory", None)
    view.pop("storedirectory", None)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="sourcedirectory and storedirectory"):
        _dest_of(reviewer, view)


def test_redactpdf_default_stub_without_name(tmp_path, monkeypatch):
    reviewer, src, store_dir = _redact_setup(tmp_path)
    view = reviewer._interface_section("redactpdf")[0]
    view.pop("name", None)
    monkeypatch.chdir(tmp_path)
    dest, orig = _dest_of(reviewer, view)
    assert orig == src
    assert dest.parent == store_dir
    assert "redacted_paper.pdf" in dest.name


def test_ensure_redact_pdf_errors(tmp_path, monkeypatch):
    reviewer, src, _ = _redact_setup(tmp_path)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(IndexError):
        reviewer.ensure_redact_pdf(9)

    src.unlink()
    with pytest.raises(FileNotFoundError, match="Source PDF"):
        with patch(
            "lynguine.access.documents.redact_pdf",
            side_effect=lambda *a, **k: None,
            create=True,
        ):
            reviewer.ensure_redact_pdf(0)


def test_ensure_redact_pdf_no_file_value(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(
        tmp_path, col_vals={"LocalDocumentLink": "", "RedactTerms": "A"}
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FileNotFoundError, match="No file value"):
        reviewer.ensure_redact_pdf(0)


def test_ensure_redact_pdf_dest_missing_after_call(tmp_path, monkeypatch):
    reviewer, _, _ = _redact_setup(tmp_path)
    monkeypatch.chdir(tmp_path)

    def _fake_redact(source, dest, terms, **kwargs):
        # Intentionally do not write dest.
        return {"matches": 0, "warnings": ["none"], "dest": str(dest)}

    with patch(
        "lynguine.access.documents.redact_pdf",
        side_effect=_fake_redact,
        create=True,
    ):
        with pytest.raises(FileNotFoundError, match="Could not create"):
            reviewer.ensure_redact_pdf(0)


def test_ensure_redact_pdf_import_error(tmp_path, monkeypatch):
    import builtins

    reviewer, _, _ = _redact_setup(tmp_path)
    monkeypatch.chdir(tmp_path)

    real_import = builtins.__import__

    def _import(name, globals=None, locals=None, fromlist=(), level=0):
        # ``from lynguine.access.documents import redact_pdf`` uses fromlist.
        if fromlist and "redact_pdf" in fromlist:
            raise ImportError("redact_pdf unavailable")
        return real_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=_import):
        with pytest.raises(ImportError, match="redact_pdf is required"):
            reviewer.ensure_redact_pdf(0)


def test_redact_pdf_button_in_document_panel():
    from referia.web.render import render_document_panel

    html = render_document_panel(
        [{"kind": "redactpdf", "n": 0, "label": "redacted", "exists": False}],
        [],
    )
    assert 'hx-post="/redact-pdf/0"' in html
    assert "Prepare redacted view" in html


def test_run_redact_pdf_success_warnings_and_prefix():
    from referia.web.routes import _run_redact_pdf

    class _Rev:
        def ensure_redact_pdf(self, n):
            assert n == 0
            return Path("/tmp/out.pdf"), {
                "matches": 0,
                "warnings": ["no matches for Alice"],
            }

    resp = _run_redact_pdf(_Rev(), 0, path_prefix="/reviews/intro")
    body = resp.body.decode()
    assert "Redacted PDF ready (0 matches)" in body
    assert "no matches for Alice" in body
    assert 'href="/reviews/intro/record-document/redactpdf/0"' in body
    assert 'data-auto-download="/reviews/intro/record-document/redactpdf/0"' in body


def test_run_redact_pdf_index_and_generic_errors():
    from referia.web.routes import _run_redact_pdf

    reviewer = MagicMock()
    reviewer.ensure_redact_pdf.side_effect = IndexError("missing")
    body = _run_redact_pdf(reviewer, 3).body.decode()
    assert "No redactpdf at index 3" in body

    reviewer.ensure_redact_pdf.side_effect = RuntimeError("secret /tmp/x")
    body = _run_redact_pdf(reviewer, 0).body.decode()
    assert "Prepare redacted PDF failed" in body
    assert "secret" not in body


def test_run_redact_pdf_uses_document_download_href():
    from referia.web.routes import _run_redact_pdf

    reviewer = MagicMock()
    reviewer.ensure_redact_pdf.return_value = (
        Path("/tmp/out.pdf"),
        {"matches": 2, "warnings": []},
    )
    reviewer.document_download_href.return_value = "/document/prepared.pdf"
    body = _run_redact_pdf(reviewer, 0).body.decode()
    assert 'href="/document/prepared.pdf"' in body
    assert "2 matches" in body


def test_post_redact_pdf_route():
    from referia.web.app import create_app

    reviewer = MagicMock()
    reviewer.index_list.return_value = ["alice"]
    reviewer.get_index.return_value = "alice"
    reviewer.get_viewer_specs.return_value = []
    reviewer.get_review_specs.return_value = []
    reviewer.get_widget_specs.return_value = []
    reviewer.render_viewer_html.return_value = ""
    reviewer.list_pdf_entries.return_value = []
    reviewer.list_url_entries.return_value = []
    reviewer.list_document_entries.return_value = []
    reviewer.ensure_redact_pdf.return_value = (
        Path("/tmp/out.pdf"),
        {"matches": 1, "warnings": []},
    )
    reviewer.document_download_href.return_value = "/document/redacted.pdf"
    reviewer._directory = "/tmp"

    with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
        app = create_app(user_file="_referia.yml", directory="/tmp")
        with TestClient(app) as client:
            response = client.post("/redact-pdf/0", data=_PANEL)
    assert response.status_code == 200
    reviewer.ensure_redact_pdf.assert_called_once_with(0)
    assert "Download" in response.text
    assert 'href="/document/redacted.pdf"' in response.text


def test_record_document_serves_redactpdf(tmp_path):
    from referia.web.app import create_app

    pdf = tmp_path / "redacted.pdf"
    pdf.write_bytes(b"%PDF-1.1\n%%EOF\n")
    reviewer = MagicMock()
    reviewer.index_list.return_value = ["alice"]
    reviewer.get_index.return_value = "alice"
    reviewer.get_viewer_specs.return_value = []
    reviewer.get_review_specs.return_value = []
    reviewer.get_widget_specs.return_value = []
    reviewer.render_viewer_html.return_value = ""
    reviewer.list_pdf_entries.return_value = []
    reviewer.list_url_entries.return_value = []
    reviewer.list_document_entries.return_value = []
    reviewer.get_record_document.return_value = pdf
    reviewer.allowed_roots_for_document.return_value = [tmp_path]
    reviewer._directory = str(tmp_path)

    with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
        app = create_app(user_file="_referia.yml", directory=str(tmp_path))
        with TestClient(app) as client:
            response = client.get(
                "/record-document/redactpdf/0", params={"index": "alice"}
            )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    reviewer.get_record_document.assert_called()
    assert reviewer.get_record_document.call_args[0][:2] == ("redactpdf", 0)


def test_root_redact_pdf_route(tmp_path):
    from referia.web.app import create_app

    config_dir = tmp_path / "reviews" / "intro"
    config_dir.mkdir(parents=True)
    (config_dir / "_referia.yml").write_text("title: test\n")

    # No document_download_href → fallback href gets path_prefix.
    rev = SimpleNamespace(
        ensure_redact_pdf=MagicMock(
            return_value=(
                Path("/tmp/out.pdf"),
                {"matches": 3, "warnings": []},
            )
        ),
        index_list=MagicMock(return_value=["alice"]),
        get_index=MagicMock(return_value="alice"),
        get_viewer_specs=MagicMock(return_value=[]),
        get_review_specs=MagicMock(return_value=[]),
        get_widget_specs=MagicMock(return_value=[]),
        render_viewer_html=MagicMock(return_value=""),
        list_pdf_entries=MagicMock(return_value=[]),
        list_url_entries=MagicMock(return_value=[]),
        list_document_entries=MagicMock(return_value=[]),
        get_row_data=MagicMock(return_value={}),
        get_value=MagicMock(return_value=""),
        affected_widgets=MagicMock(return_value=set()),
        _directory=str(config_dir),
        set_index=MagicMock(),
    )

    with patch("referia.assess.web_review.WebReviewer", return_value=rev):
        app = create_app(root=str(tmp_path))
        with TestClient(app) as client:
            response = client.post("/reviews/intro/redact-pdf/0", data=_PANEL)
    assert response.status_code == 200
    assert "3 matches" in response.text
    assert "/reviews/intro/record-document/redactpdf/0" in response.text
    rev.ensure_redact_pdf.assert_called_once_with(0)
