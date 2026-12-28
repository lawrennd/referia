"""referia's overrides work with lynguine's cell access by index (lynguine CIP-0040)."""

import numpy as np
import pandas as pd
import pytest

from lynguine.assess.compute import Compute as LynguineCompute
from referia.assess.compute import Compute
from referia.assess.data import CustomDataFrame


class HookedFrame(CustomDataFrame):
    """A frame that lists the record each hook runs for."""

    def compute_pre(self):
        self.__dict__.setdefault("hooks", []).append(("pre", self._index))

    def compute_post(self):
        self.__dict__.setdefault("hooks", []).append(("post", self._index))


def _frame():
    frame = HookedFrame(
        pd.DataFrame(
            {
                "read": [1, 2],
                "tick": [np.nan, np.nan],
                "number": [1.0, 2.0],
                "shared": ["p", "p"],
                "fixed": ["z", "z"],
            },
            index=pd.Index(["r1", "r2"], name="key"),
        ),
        colspecs={
            "input": ["read"],
            "output": ["tick", "number"],
            "parameters": ["shared"],
            "constants": ["fixed"],
        },
    )
    frame.set_index("r1")
    frame.set_column("number")
    frame.hooks = []
    return frame


def _by_focus(frame, index, column, value):
    frame.set_index(index)
    frame.set_column(column)
    frame.set_value(value)


def _by_cell(frame, index, column, value):
    frame.set_cell(index, column, value)


both = pytest.mark.parametrize("write", [_by_focus, _by_cell])


@both
def test_a_tick_in_an_empty_column_is_stored_as_boolean(write):
    frame = _frame()
    write(frame, "r2", "tick", True)
    assert str(frame.store_partition("output")["tick"].dtype) == "boolean"
    assert bool(frame.get_cell("r2", "tick")) is True


@both
def test_text_can_be_written_to_a_number_column(write):
    frame = _frame()
    write(frame, "r2", "number", "text")
    assert frame.store_partition("output")["number"].tolist() == [1.0, "text"]


@both
@pytest.mark.parametrize("column", ["read", "fixed"])
def test_read_only_columns_are_refused(write, column):
    frame = _frame()
    with pytest.raises(KeyError, match="immutable"):
        write(frame, "r2", column, 5)


@both
def test_a_parameter_is_written(write):
    frame = _frame()
    write(frame, "r2", "shared", "q")
    assert frame.get_cell("r1", "shared") == "q"


def test_set_cell_runs_no_hooks_and_leaves_the_focus():
    frame = _frame()
    frame.set_cell("r2", "number", 9.0)
    assert frame.get_cell("r2", "number") == 9.0
    assert frame.hooks == []
    assert (frame._index, frame._column) == ("r1", "number")


def test_a_series_entry_is_written_by_name():
    frame = CustomDataFrame(
        pd.DataFrame({"day": ["a", "b"], "score": [1, 2]}, index=["r1", "r1"]),
        colspecs={"writeseries": ["day", "score"]},
    )
    frame.set_cell("r1", "score", "good", selector="day", subindex="b")
    assert frame.store_partition("writeseries")["score"].tolist() == [1, "good"]


@pytest.mark.parametrize("column", [None, "_"])
def test_no_column_reads_as_none_without_choosing_a_record(column):
    frame = _frame()
    frame._index, frame._column = None, column
    assert frame.get_value() is None
    assert frame._index is None and frame.hooks == []


def test_a_parameter_is_written_without_choosing_a_record():
    frame = _frame()
    frame._index, frame._column = None, "shared"
    frame.set_value("q")
    assert frame._index is None and frame.hooks == []
    assert frame.get_cell(None, "shared") == "q"


WHERE = {"index": "r2", "selector": "day", "subindex": "b"}


@pytest.mark.parametrize("where", [{}, {"index": "r2"}, WHERE])
def test_plan_and_run_pass_on_only_what_they_are_given(monkeypatch, where):
    seen = []
    monkeypatch.setattr(
        LynguineCompute, "plan", lambda self, data, compute, **kw: seen.append(kw)
    )
    monkeypatch.setattr(
        LynguineCompute, "run", lambda self, data, interface, **kw: seen.append(kw)
    )
    compute = Compute.__new__(Compute)
    compute.plan("data", {}, **where)
    compute.run("data", {}, **where)
    assert seen == [where, where]


@both
def test_a_parameter_write_is_seen_by_the_mapping(write):
    frame = _frame()
    frame.update_name_column_map(name="shared", column="shared")
    frame.set_index("r2")
    assert frame.mapping()["shared"] == "p"
    write(frame, "r2", "shared", "q")
    assert frame.mapping()["shared"] == "q"


def _series_frame(store):
    """Record r1 has entries a and b, r2 has c, and r3 has none. The focus is r2."""
    frame = CustomDataFrame(
        pd.DataFrame(
            {"name": ["x", "x", "y"], "day": ["a", "b", "c"], "score": [1, 2, 3]},
            index=["r1", "r1", "r2"],
        ),
        colspecs={"output": ["name"], store: ["day", "score"]},
    )
    frame._d["output"].loc["r3"] = "z"
    frame.set_index("r2")
    frame.set_selector("day")
    for column in ("name", "day", "score"):
        frame.update_name_column_map(name=column, column=column)
    return frame


@pytest.mark.parametrize("store", ["writeseries", "series", "series_cache"])
def test_an_index_alone_gives_the_entry_that_moving_there_would(store):
    frame = _series_frame(store)
    before = (frame._index, frame._column, frame._selector, frame._subindex)
    by_index = frame.mapping(index="r1")
    assert by_index["day"] == "a" and by_index["score"] == 1
    assert (frame._index, frame._column, frame._selector, frame._subindex) == before
    frame.set_index("r1")
    assert frame.mapping() == by_index


def test_a_record_with_no_entries_is_read_without_adding_one():
    frame = _series_frame("writeseries")
    assert frame.mapping(index="r3") == {"name": "z"}
    assert "r3" not in frame.store_partition("writeseries").index


def _spec(field, **settings):
    return {
        "function": "render_liquid",
        "field": field,
        "refresh": True,
        "args": {"template": "T{{a}}"},
        **settings,
    }


def test_a_compute_by_index_uses_the_first_entry_and_leaves_the_focus():
    frame = _series_frame("writeseries")
    before = (frame._index, frame._column, frame._selector, frame._subindex)
    plan = Compute({}).plan(frame, _spec("name", row_args={"a": "score"}), index="r1")
    assert (plan.index, plan.selector, plan.subindex) == ("r1", "day", "a")
    assert plan.kwargs["a"] == 1
    assert (frame._index, frame._column, frame._selector, frame._subindex) == before


def test_run_all_writes_each_record_and_runs_no_hooks():
    frame = _frame()
    Compute({}).run_all(frame, {"compute": _spec("tick", row_args={"a": "read"})})
    assert [frame.get_cell(index, "tick") for index in ("r1", "r2")] == ["T1", "T2"]
    assert frame.hooks == []
    assert (frame._index, frame._column) == ("r1", "number")


def test_an_applied_compute_follows_the_write_rules():
    # A blank in a number column is stored as a missing value, as set_value stores it.
    frame = _frame()
    compute = Compute({})
    spec = {**_spec("number"), "args": {"template": ""}}
    plan = compute.plan(frame, spec, index="r2")
    compute.apply(frame, plan, compute.call(plan))
    applied = frame.get_cell("r2", "number")
    other = _frame()
    _by_focus(other, "r2", "number", "")
    assert repr(applied) == repr(other.get_cell("r2", "number"))
    assert frame.hooks == []
