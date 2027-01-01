"""File names and URLs from review data must not reach a shell.

Stub programs come first on PATH, so no test opens a real one.
"""

import os
import subprocess
from unittest.mock import patch

import pytest

from referia.exceptions import ComputeError
from referia.system import Sys
from referia.util.text import pdf_extract_comments

HOSTILE_STEMS = [
    "report$(touch INJECTED)",
    "report`touch INJECTED`",
    'report"; touch INJECTED; "',
    "report$HOME",
    "-a report",
]
EXTENSIONS = [".html", ".pdf", ".ipynb", ".mp4", ".py", ".docx", ".md", ".markdown"]
OPENERS = [
    "open_localfile",
    "open_directory",
    "open_markdown",
    "open_python",
    "open_docx",
    "open_ipynb",
    "open_pdf",
    "open_video",
]


def _stub(tmp_path, monkeypatch, name, extra=""):
    """Put a program first on PATH that only records its arguments."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "arguments"
    program = bin_dir / name
    program.write_text(
        f"#!/bin/sh\nprintf '%s\\0' \"$@\" >> '{log}'\n{extra}\n", encoding="utf-8"
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    def arguments():
        return log.read_text(encoding="utf-8").split("\0")[:-1]

    return work, arguments


@pytest.fixture
def opened(tmp_path, monkeypatch):
    return _stub(tmp_path, monkeypatch, "open")


@pytest.mark.parametrize("extension", EXTENSIONS)
@pytest.mark.parametrize("stem", HOSTILE_STEMS)
def test_localfile_name_is_passed_unchanged(opened, stem, extension):
    work, arguments = opened
    name = stem + extension
    (work / name).write_text("", encoding="utf-8")

    Sys({}).open_localfile(name)

    assert arguments() == ["--background", "--", name]
    assert os.listdir(work) == [name]


@pytest.mark.parametrize("stem", HOSTILE_STEMS)
def test_directory_name_is_passed_unchanged(opened, stem):
    work, arguments = opened
    (work / stem).mkdir()

    Sys({}).open_localfile(stem)

    assert arguments() == ["--background", "--", stem]
    assert os.listdir(work) == [stem]


@pytest.mark.parametrize("opener", OPENERS)
def test_every_opener_avoids_the_shell(opened, opener):
    work, arguments = opened
    name = HOSTILE_STEMS[0]

    getattr(Sys({}), opener)(name)

    assert arguments() == ["--background", "--", name]
    assert os.listdir(work) == []


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/?a=1&b=2#part",
        "https://example.com/$(touch INJECTED)",
        "https://example.com/`touch INJECTED`",
        'https://example.com/"; touch INJECTED; "',
        "-e",
    ],
)
def test_url_is_passed_unchanged(opened, url):
    work, arguments = opened

    Sys({}).open_url(url)

    assert arguments() == ["-a", "Google Chrome.app", "--background", "--", url]
    assert os.listdir(work) == []


def test_browser_setting_is_passed_unchanged(opened):
    work, arguments = opened
    browser = "Browser$(touch INJECTED).app"

    Sys({"browser": browser}).open_url("https://example.com/")

    assert arguments()[:2] == ["-a", browser]
    assert os.listdir(work) == []


def test_view_files_does_not_run_a_name(opened):
    work, arguments = opened
    name = "report$(touch INJECTED).html"
    (work / name).write_text("", encoding="utf-8")

    Sys({"localpdf": [{"file": name, "directory": str(work)}]}).view_files(None)

    assert arguments() == ["--background", "--", str(work / name)]
    assert os.listdir(work) == [name]


@pytest.mark.parametrize("method", ["open_pdf", "open_url"])
def test_failing_open_does_not_raise(tmp_path, monkeypatch, method):
    _, arguments = _stub(tmp_path, monkeypatch, "open", extra="exit 1")

    getattr(Sys({}), method)("missing")

    assert arguments()[-1] == "missing"


@pytest.mark.parametrize("method", ["open_pdf", "open_url"])
def test_absent_open_does_not_raise(method):
    with patch.object(subprocess, "run", side_effect=FileNotFoundError("open")) as run:
        getattr(Sys({}), method)("missing")

    run.assert_called_once()


@pytest.mark.parametrize("stem", HOSTILE_STEMS)
def test_pdf_comments_name_is_passed_unchanged(tmp_path, monkeypatch, stem):
    write_output = (
        'while [ $# -gt 0 ]; do\n'
        '  if [ "$1" = "-o" ]; then echo "[]" > "$2"; fi\n'
        "  shift\n"
        "done"
    )
    work, arguments = _stub(tmp_path, monkeypatch, "pdfannots", extra=write_output)
    name = stem + ".pdf"
    (work / name).write_bytes(b"")

    assert pdf_extract_comments(name) == ""

    assert arguments()[-2:] == ["--", name]
    assert os.listdir(work) == [name]


def test_absent_pdfannots_is_reported(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"")

    with patch.object(subprocess, "run", side_effect=FileNotFoundError("pdfannots")):
        with pytest.raises(ComputeError, match="pdfannots"):
            pdf_extract_comments("a.pdf", directory=str(tmp_path))
