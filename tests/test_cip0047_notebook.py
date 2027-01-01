"""``localfile`` in the notebook (CIP-0047, step 3).

``open_localfile`` is replaced throughout, so no program is ever opened.
"""
import tempfile
from pathlib import Path

import pytest

from referia.system import Sys

OLDER_KINDS = ["localpdf", "localvideo", "localipynb", "localdocx", "localdirectory"]


class _Data:
    """The parts of the data object that ``view_file`` uses."""

    def __init__(self, **values):
        self._values = values

    def get_value_column(self, column):
        return self._values[column]

    def get_index(self):
        return "alice"


@pytest.fixture
def opened(monkeypatch):
    """Record (path, contents) of each file that would be opened."""
    calls = []

    def record(self, filename):
        path = Path(filename)
        calls.append((filename, path.read_text() if path.is_file() else None))

    def fail(*args, **kwargs):
        raise AssertionError("a program would have been opened")

    monkeypatch.setattr(Sys, "open_localfile", record)
    monkeypatch.setattr("os.system", fail)
    monkeypatch.setattr("subprocess.run", fail)
    return calls


def _write(folder, *names):
    for name in names:
        (folder / name).write_text(f"contents of {name}")


@pytest.mark.parametrize("kind", ["localfile", *OLDER_KINDS])
@pytest.mark.parametrize("in_list", [True, False])
def test_entry_is_opened(tmp_path, opened, kind, in_list):
    _write(tmp_path, "a.html")
    view = {"directory": str(tmp_path), "field": "Report"}
    system = Sys({kind: [view] if in_list else view})
    system.view_files(_Data(Report="a.html"))
    assert opened == [(str(tmp_path / "a.html"), "contents of a.html")]


def test_folder_is_opened(tmp_path, opened):
    (tmp_path / "folder").mkdir()
    Sys({"localdirectory": [{"directory": str(tmp_path), "file": "folder"}]}).view_files(_Data())
    assert opened == [(str(tmp_path / "folder"), None)]


def test_all_settings_are_opened_in_order(tmp_path, opened):
    kinds = ["localpdf", "localfile", "localvideo", "localipynb", "localdocx", "localdirectory"]
    _write(tmp_path, *kinds)
    config = {k: [{"directory": str(tmp_path), "file": k}] for k in reversed(kinds)}
    Sys(config).view_files(_Data())
    assert [Path(name).name for name, _ in opened] == kinds
    assert all(len(config[k]) == 1 for k in kinds), "the config was changed"


def test_nothing_to_open(opened):
    Sys({"title": "No documents"}).view_files(_Data())
    Sys({"localfile": None}).view_files(_Data())
    assert opened == []


def test_field_with_a_list_opens_every_file(tmp_path, opened):
    _write(tmp_path, "a.txt", "b.txt")
    Sys({"localfile": [{"directory": str(tmp_path), "field": "Files"}]}).view_files(
        _Data(Files=["a.txt", "b.txt"])
    )
    assert [text for _, text in opened] == ["contents of a.txt", "contents of b.txt"]


@pytest.mark.parametrize("blank", [None, float("nan")])
def test_blank_value_in_a_list_does_not_reopen_the_last_file(tmp_path, opened, blank):
    _write(tmp_path, "a.txt", "b.txt")
    Sys({"localfile": [{"directory": str(tmp_path), "field": "Files"}]}).view_files(
        _Data(Files=["a.txt", blank, "b.txt"])
    )
    assert [text for _, text in opened] == ["contents of a.txt", "contents of b.txt"]


def test_missing_file_is_not_opened(tmp_path, opened):
    Sys({"localfile": [{"directory": str(tmp_path), "file": "gone.txt"}]}).view_files(_Data())
    assert opened == []


def test_temp_file_opens_a_copy_of_each_file(tmp_path, opened, monkeypatch):
    source, temp = tmp_path / "source", tmp_path / "temp"
    source.mkdir()
    temp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(temp))
    _write(source, "a.txt", "b.txt")
    system = Sys(
        {"localfile": [{"directory": str(source), "field": "Files", "temp_file": True}]}
    )
    system.view_files(_Data(Files=["a.txt", "b.txt"]))
    assert [text for _, text in opened] == ["contents of a.txt", "contents of b.txt"]
    assert {Path(name).parent for name, _ in opened} == {temp}
    assert {Path(name).suffix for name, _ in opened} == {".txt"}

    system.clear_temp_files()
    assert list(temp.iterdir()) == []
    assert len(list(source.iterdir())) == 2
