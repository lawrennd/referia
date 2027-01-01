"""Faults that ty found when its exceptions list was cleared (CIP-0041)."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from referia.assess.compute import Compute
from referia.assess.data import CustomDataFrame
from referia.assess.review import Reviewer
from referia.assess.variants import VariantError, _variant_parameters
from referia.system import Sys
from referia.util import llm, widgets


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


def test_preprocess_without_an_interface_runs_only_the_stored_operations():
    frame = _preprocess(None)
    assert list(frame.index) == ["r1", "r2"]


def test_copy_file_needs_data_to_extract_pages(tmp_path):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF")
    view = {"pages": {"first": "start", "last": "end"}}
    with pytest.raises(ValueError, match="needs data"):
        Sys.__new__(Sys).copy_file(str(source), str(tmp_path / "b.pdf"), view)


def test_draft_email_attaches_each_file():
    with patch("referia.system.Message", create=True) as message:
        Sys.__new__(Sys).draft_email(attach=["a.pdf", "", "b.pdf"])
    attached = [call.args[0] for call in message.return_value.add_attachment.call_args_list]
    assert attached == [Path("a.pdf"), Path("b.pdf")]


def test_global_consts_with_different_names_are_joined():
    frame = _frame()
    frame._augment_global_consts(
        [
            {"select": "first", "local": {"alpha": 1}},
            {"select": "second", "local": {"beta": 2}},
        ]
    )
    assert frame._global_consts.name == "first_second"
    assert frame._global_consts.to_dict() == {"alpha": 1, "beta": 2}


def test_series_rows_are_gathered_into_entries():
    frame = _frame()
    frame.interface = {}
    rows = pd.DataFrame({"person": ["p1", "p1", "p2"], "Mark Given": [1, 2, 3]})
    out = frame._finalize_df(rows, {"index": "person", "series": True})
    marks = {person: [e["markGiven"] for e in out.loc[person, "entries"]] for person in out.index}
    assert marks == {"p1": [1, 2], "p2": [3]}


def test_variant_of_a_stage_without_a_parameters_file_is_an_error():
    with pytest.raises(VariantError, match="01_read"):
        _variant_parameters({"id": "01_read", "path": "01_read.md", "meta": {}}, {"a": 1})


def _load_copy(name, blocked):
    """A second copy of module *name*, loaded as if the *blocked* modules were missing."""
    spec = importlib.util.find_spec(name)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {missing: None for missing in blocked}):
        spec.loader.exec_module(module)
    return module


def test_llm_module_loads_without_its_optional_packages():
    llm = _load_copy("referia.util.llm", ["langchain_openai", "tenacity", "diskcache"])
    assert not (llm.LANGCHAIN_AVAILABLE or llm.TENACITY_AVAILABLE or llm.DISKCACHE_AVAILABLE)
    with pytest.raises(llm.LLMConfigError):
        llm.LLMManager()


def test_compute_module_loads_without_the_llm_module():
    compute = _load_copy("referia.assess.compute", ["referia.util.llm"])
    assert compute.LLM_AVAILABLE is False
    assert compute.get_llm_manager is None


def _call_without_tenacity(client, attempts):
    manager = SimpleNamespace(
        get_client=lambda provider, model: client, retry_attempts=attempts, retry_backoff=0
    )
    with patch.object(llm, "TENACITY_AVAILABLE", False):
        return llm.LLMManager._call_with_retry(manager, "openai", "m", [], 0.0, None)


def test_retry_without_tenacity():
    client = MagicMock()
    client.invoke.side_effect = [RuntimeError("busy"), "reply"]
    with patch("time.sleep"):
        assert _call_without_tenacity(client, 2) == "reply"
    client.invoke.side_effect = RuntimeError("still busy")
    with patch("time.sleep"), pytest.raises(RuntimeError, match="still busy"):
        _call_without_tenacity(client, 2)
    with pytest.raises(llm.LLMProviderError, match="retry_attempts"):
        _call_without_tenacity(client, 0)
