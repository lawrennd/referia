"""Faults that ty found when its exceptions list was cleared (CIP-0041)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from referia.assess.compute import Compute
from referia.assess.data import CustomDataFrame
from referia.assess.review import Reviewer
from referia.system import Sys
from referia.util import widgets


def _frame():
    return CustomDataFrame(
        pd.DataFrame({"notes": ["a", "b"], "score": [1.0, 2.0]}, index=["r1", "r2"]),
        colspecs={"output": ["notes", "score"]},
    )


def test_move_file_moves_the_file(tmp_path):
    source, target = tmp_path / "a.png", tmp_path / "b.png"
    source.write_text("image")
    Sys.__new__(Sys).move_file(str(source), str(target))
    assert target.read_text() == "image"
    assert not source.exists()


@pytest.mark.parametrize("method", ["create_document", "create_summary_document"])
def test_excel_document_says_it_is_not_supported(method):
    with pytest.raises(NotImplementedError, match="excel"):
        getattr(Sys.__new__(Sys), method)({"type": "excel"})


def test_copy_file_copies_a_pdf_without_a_view(tmp_path):
    source, target = tmp_path / "a.pdf", tmp_path / "b.pdf"
    source.write_bytes(b"%PDF")
    Sys.__new__(Sys).copy_file(str(source), str(target))
    assert target.read_bytes() == b"%PDF"


def test_compute_onchange_passes_the_changed_column():
    data = MagicMock()
    data.get_compute_index.return_value = "r1"
    reviewer = SimpleNamespace(
        index=pd.Index(["r1"]),
        _data=data,
        _interface={"compute": {}},
        _system=Sys.__new__(Sys),
        get_column=lambda: "notes",
    )
    Reviewer.compute_onchange(reviewer)
    data.compute.run_onchange.assert_called_once_with(data, "r1", "notes")


def test_template_with_an_unknown_use_is_an_error():
    with pytest.raises(ValueError, match="nonsense"):
        Reviewer.template_to_value(SimpleNamespace(), {"use": "nonsense"})


def test_drop_column_and_filter_rows_work_on_a_real_frame():
    frame = _frame()
    frame.filter_rows(pd.Series([True, False], index=["r1", "r2"]))
    assert list(frame.index) == ["r1"]
    frame.drop_column("notes")
    assert "notes" not in frame._d["output"].columns


def _preprocess(interface):
    frame = _frame()
    compute = Compute.__new__(Compute)

    def prep(settings, data):
        assert data is frame
        return {"function": settings["function"], "args": {}}

    with patch("lynguine.assess.compute.Compute.preprocess"):
        with patch.object(compute, "prep", side_effect=prep):
            compute.preprocess(frame, interface)
    return frame


def test_preprocess_gives_prep_the_data():
    frame = _preprocess(
        {"compute": {"preprocessor": {"field": "score", "function": lambda df: [3.0, 4.0]}}}
    )
    assert list(frame.to_pandas()["score"]) == [3.0, 4.0]


@pytest.mark.parametrize("as_list", [True, False])
def test_preprocess_applies_filters(as_list):
    entry = {"function": lambda df: pd.Series([False, True], index=["r1", "r2"])}
    frame = _preprocess({"compute": {"filter": [entry] if as_list else entry}})
    assert list(frame.index) == ["r2"]


def test_data_preprocess_passes_its_interface():
    frame = SimpleNamespace(compute=MagicMock(), interface={"compute": {}})
    CustomDataFrame.preprocess(frame)
    frame.compute.preprocess.assert_called_once_with(data=frame, interface=frame.interface)


def test_declared_widget_names_match_the_generated_ones():
    listed = {w["name"] for w in widgets.list_stateful_widgets}
    expected = listed | {f"Element{name}" for name in listed}
    declared = {n for n, t in widgets.__annotations__.items() if "Widget]" in str(t)}
    assert declared == expected
    assert all(callable(getattr(widgets, name)) for name in expected)
