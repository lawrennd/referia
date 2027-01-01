"""Gathering a series into ``entries`` keeps every column."""

import pandas as pd
import pytest

from referia.assess.data import CustomDataFrame


def _entries(rows, **interface):
    frame = CustomDataFrame(pd.DataFrame({"a": [1]}), colspecs={"output": ["a"]})
    frame.interface = {}
    out = frame._finalize_df(
        pd.DataFrame(rows), {"index": "person", "series": True, **interface}
    )
    return out["entries"].to_dict()


def test_plain_and_renamed_columns_are_both_kept():
    rows = {"person": ["p1", "p1", "p2"], "mark": [1, 2, 3], "Mark Given": [4, 5, 6]}
    assert _entries(rows) == {
        "p1": [{"mark": 1, "markGiven": 4}, {"mark": 2, "markGiven": 5}],
        "p2": [{"mark": 3, "markGiven": 6}],
    }


@pytest.mark.parametrize("names", [["mark", "first"], ["first", "mark"]])
def test_columns_that_swap_names_keep_their_own_values(names):
    mapping = dict(zip(names, reversed(names)))
    rows = {"person": ["p1"], "mark": [1], "first": [2]}
    assert _entries(rows, mapping=mapping) == {"p1": [{"first": 1, "mark": 2}]}
