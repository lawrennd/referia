"""CIP-002B: ``WebReviewer.run_populate_batch`` over lynguine's plan / call / apply."""

from __future__ import annotations

import os
import threading
import time
from unittest.mock import MagicMock

import pytest

from lynguine.assess.compute import Compute

MAIN = threading.get_ident()


class _Store:
    """Row-addressable frame that records which thread reads and writes it."""

    def __init__(self, rows, columns):
        self.index = list(rows)
        self.columns = list(columns)
        self.values = {row: dict(vals) for row, vals in rows.items()}
        self._index = self.index[0]
        self.touch_threads: set = set()
        self.write_order: list = []

    def get_index(self):
        return self._index

    def set_index(self, index):
        self.touch_threads.add(threading.get_ident())
        self._index = index

    def get_value_column(self, column):
        self.touch_threads.add(threading.get_ident())
        return self.values[self._index].get(column)

    def ismutable(self, column):
        return True

    def _require_column(self, column):
        pass

    def _read_cell(self, index, column, selector=None, subindex=None):
        self.touch_threads.add(threading.get_ident())
        return self.values[index].get(column)

    def _put_cell(self, index, column, value, selector=None, subindex=None):
        self.touch_threads.add(threading.get_ident())
        self.write_order.append((index, column))
        self.values[index][column] = value


def _entry(name, function, effect="external", context=False):
    return {
        "name": name,
        "function": function,
        "context": context,
        "default_args": {},
        "effect": effect,
    }


@pytest.fixture
def compute(mocker):
    mocker.patch("lynguine.assess.compute.Compute.load_liquid")
    mocker.patch("lynguine.assess.compute.Compute.add_liquid_filters")
    interface = MagicMock()
    data = {"compute": [], "precompute": [], "postcompute": []}
    interface.__getitem__.side_effect = data.__getitem__
    interface.__iter__.side_effect = data.__iter__
    interface.__contains__.side_effect = data.__contains__
    interface._directory = "."
    engine = Compute(interface)
    engine.logger = MagicMock()
    engine._liquid_env = MagicMock()
    mocker.patch.object(engine, "resolve_arg_types", return_value={})
    return engine


def _registry(mocker, compute, entries):
    mocker.patch.object(compute, "_compute_functions_list", return_value=entries)


def _reviewer(compute, store, directory):
    from referia.assess.web_review import WebReviewer

    reviewer = WebReviewer.__new__(WebReviewer)
    store._compute = compute
    reviewer._data = store
    reviewer._directory = str(directory)
    reviewer._sync_candidate_store_status = lambda: None
    return reviewer


ROWS = {f"r{i}": {"text": f"row {i}"} for i in range(12)}
SHOUT = {"field": "out", "function": "slow_shout", "row_args": {"text": "text"}}


def _slow_shout_recording(threads):
    def slow_shout(text):
        threads.add(threading.get_ident())
        # Later rows finish first, so completion order differs from index order.
        time.sleep(0.003 * (12 - int(text.split()[1])))
        return text.upper()

    return slow_shout


def test_pooled_rows_land_in_place_and_frame_stays_on_one_thread(compute, mocker, tmp_path):
    call_threads: set = set()
    _registry(mocker, compute, [_entry("slow_shout", _slow_shout_recording(call_threads))])
    store = _Store(ROWS, columns=("text", "out"))
    failed = _reviewer(compute, store, tmp_path).run_populate_batch(
        list(ROWS), {"compute": SHOUT}, concurrency=4
    )

    assert failed == {}
    assert {row: vals["out"] for row, vals in store.values.items()} == {
        row: vals["text"].upper() for row, vals in ROWS.items()
    }
    assert len(call_threads - {MAIN}) > 1
    assert store.touch_threads == {MAIN}
    assert [idx for idx, _ in store.write_order] == list(ROWS)


def test_concurrency_one_matches_serial_run_populate(compute, mocker, tmp_path):
    call_threads: set = set()
    _registry(mocker, compute, [_entry("slow_shout", _slow_shout_recording(call_threads))])

    serial = _Store(ROWS, columns=("text", "out"))
    reviewer = _reviewer(compute, serial, tmp_path)
    for idx in ROWS:
        serial.set_index(idx)
        reviewer.run_populate({"compute": SHOUT})

    batched = _Store(ROWS, columns=("text", "out"))
    failed = _reviewer(compute, batched, tmp_path).run_populate_batch(
        list(ROWS), {"compute": SHOUT}, concurrency=1
    )

    assert failed == {}
    assert batched.values == serial.values
    assert call_threads == {MAIN}


def test_multi_entry_compute_chains_across_the_batch(compute, mocker, tmp_path):
    _registry(
        mocker,
        compute,
        [
            _entry("slow_shout", _slow_shout_recording(set())),
            _entry("exclaim", lambda text: text + "!"),
        ],
    )
    spec = [SHOUT, {"field": "final", "function": "exclaim", "row_args": {"text": "out"}}]
    store = _Store(ROWS, columns=("text", "out", "final"))
    failed = _reviewer(compute, store, tmp_path).run_populate_batch(
        list(ROWS), {"compute": spec}, concurrency=4
    )

    assert failed == {}
    assert store.values["r7"]["final"] == "ROW 7!"
    assert all(vals["final"] == vals["text"].upper() + "!" for vals in store.values.values())


def test_one_failing_row_does_not_stop_the_others(compute, mocker, tmp_path):
    def picky(text):
        if text == "row 3":
            raise ValueError("bad row")
        return text.upper()

    _registry(mocker, compute, [_entry("picky", picky), _entry("exclaim", lambda text: text + "!")])
    spec = [
        {"field": "out", "function": "picky", "row_args": {"text": "text"}},
        {"field": "final", "function": "exclaim", "row_args": {"text": "out"}},
    ]
    store = _Store(ROWS, columns=("text", "out", "final"))
    failed = _reviewer(compute, store, tmp_path).run_populate_batch(
        list(ROWS), {"compute": spec}, concurrency=4
    )

    assert list(failed) == ["r3"]
    assert isinstance(failed["r3"], ValueError)
    assert "final" not in store.values["r3"]
    assert store.values["r4"]["final"] == "ROW 4!"


@pytest.mark.parametrize(
    "entry, spec_extra",
    [
        ({"effect": "pure"}, {}),
        ({"effect": None}, {}),
        ({"context": True}, {}),
        ({}, {"function_args": {"helper": "helper"}}),
    ],
    ids=["pure", "undeclared", "context", "function_args"],
)
def test_non_poolable_entries_run_serially(compute, mocker, tmp_path, entry, spec_extra):
    call_threads: set = set()
    shout = _slow_shout_recording(call_threads)
    if entry.get("context"):
        def fn(_ctx, text):
            return shout(text)
    elif spec_extra:
        def fn(text, helper=None):
            return shout(text)
    else:
        fn = shout
    _registry(
        mocker,
        compute,
        [_entry("slow_shout", fn, **entry), _entry("helper", lambda: None, effect="pure")],
    )
    spec = dict(SHOUT, **spec_extra)
    store = _Store(ROWS, columns=("text", "out"))
    failed = _reviewer(compute, store, tmp_path).run_populate_batch(
        list(ROWS), {"compute": spec}, concurrency=8
    )

    assert failed == {}
    assert call_threads == {MAIN}
    assert store.values["r5"]["out"] == "ROW 5"


def test_working_directory_held_for_pooled_calls(compute, mocker, tmp_path):
    seen: set = set()

    def where(text):
        seen.add(os.getcwd())
        return text

    _registry(mocker, compute, [_entry("where", where)])
    before = os.getcwd()
    store = _Store(ROWS, columns=("text", "out"))
    _reviewer(compute, store, tmp_path).run_populate_batch(
        list(ROWS), {"compute": {"field": "out", "function": "where", "row_args": {"text": "text"}}},
        concurrency=4,
    )

    assert seen == {os.path.realpath(tmp_path)} or seen == {str(tmp_path)}
    assert os.getcwd() == before


def test_filled_rows_are_skipped_without_a_call(compute, mocker, tmp_path):
    calls: list = []
    _registry(mocker, compute, [_entry("shout", lambda text: calls.append(text) or text.upper())])
    rows = dict(ROWS)
    rows["r0"] = {"text": "row 0", "out": "kept"}
    store = _Store(rows, columns=("text", "out"))
    _reviewer(compute, store, tmp_path).run_populate_batch(
        list(rows), {"compute": dict(SHOUT, function="shout")}, concurrency=4
    )

    assert store.values["r0"]["out"] == "kept"
    assert "row 0" not in calls
