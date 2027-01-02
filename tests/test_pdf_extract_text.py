"""``pdf_extract_text`` returns only the pages asked for, from a real PDF."""

import warnings
from unittest.mock import Mock, patch

import numpy as np
import pytest

from referia.util.text import pdf_extract_text

PAGES = ["Alpha opening", "Bravo middle", "Charlie closing"]


def _write_pdf(path, pages):
    """Write a small PDF with one line of text on each page."""
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for n, text in enumerate(pages):
        stream = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET"
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * n} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")

    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    body += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(body.encode("ascii"))


@pytest.fixture
def pdf_dir(tmp_path):
    _write_pdf(tmp_path / "three.pdf", PAGES)
    return str(tmp_path)


def _pages_found(text):
    return [number for number, page in enumerate(PAGES, start=1) if page in text]


@pytest.mark.parametrize(
    "start_page, end_page, expected",
    [
        (None, None, [1, 2, 3]),
        (2, 2, [2]),
        (1, 1, [1]),
        (1, 2, [1, 2]),
        (2, None, [2, 3]),
        (None, 2, [1, 2]),
        (2, 99, [2, 3]),
    ],
)
def test_returns_only_the_pages_asked_for(pdf_dir, start_page, end_page, expected):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        text = pdf_extract_text(
            "three.pdf", directory=pdf_dir, start_page=start_page, end_page=end_page
        )
    assert _pages_found(text) == expected


@pytest.mark.parametrize("start_page", [2.0, np.float64(2), np.int64(2), "2"])
def test_page_numbers_as_review_data_holds_them(pdf_dir, start_page):
    """A column with gaps holds floats, and a text box holds strings."""
    text = pdf_extract_text("three.pdf", directory=pdf_dir, start_page=start_page, end_page=2)
    assert _pages_found(text) == [2]


@pytest.mark.parametrize("empty", [float("nan"), ""])
def test_an_empty_page_number_counts_as_not_given(pdf_dir, empty):
    text = pdf_extract_text("three.pdf", directory=pdf_dir, start_page=empty, end_page=2)
    assert _pages_found(text) == [1, 2]
    text = pdf_extract_text("three.pdf", directory=pdf_dir, start_page=empty, end_page=empty)
    assert _pages_found(text) == [1, 2, 3]


@pytest.mark.parametrize("start_page, end_page", [(4, None), (4, 9), (3, 2), (None, 0)])
def test_a_range_with_no_pages_warns_and_returns_nothing(pdf_dir, start_page, end_page):
    """It must not fall back to the whole document."""
    with pytest.warns(UserWarning, match="has no pages in the range"):
        text = pdf_extract_text(
            "three.pdf", directory=pdf_dir, start_page=start_page, end_page=end_page
        )
    assert text == ""


def test_max_chars_applies_to_the_pages_asked_for(pdf_dir):
    text = pdf_extract_text("three.pdf", directory=pdf_dir, start_page=2, max_chars=5)
    assert text == "Bravo\n\n[Text truncated...]"


def _custom_query(**kwargs):
    from referia.assess.compute import Compute
    from referia.config.interface import Interface

    compute = Compute(Interface({"compute": []}, directory="/tmp", user_file="test.yml"))
    query = next(
        f["function"] for f in compute._llm_functions_list() if f["name"] == "llm_custom_query"
    )
    manager = Mock()
    manager.call.return_value = "An answer."
    with patch("referia.assess.compute.get_llm_manager", return_value=manager):
        answer = query(custom_prompt="What is this about?", filename="three.pdf", **kwargs)
    return answer, manager


def test_llm_custom_query_sends_only_the_pages_asked_for(pdf_dir):
    answer, manager = _custom_query(directory=pdf_dir, start_page=2, end_page=2)
    assert answer == "An answer."
    assert _pages_found(manager.call.call_args.kwargs["prompt"]) == [2]


def test_llm_custom_query_does_not_call_the_model_when_no_page_is_in_range(pdf_dir):
    with pytest.warns(UserWarning, match="has no pages in the range"):
        answer, manager = _custom_query(directory=pdf_dir, start_page=40)
    assert "Could not extract text from three.pdf" in answer
    assert "start_page=40" in answer
    manager.call.assert_not_called()
