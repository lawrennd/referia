"""An application can give a run its date (lynguine CIP-0044)."""

import datetime

import pytest

from referia.assess.compute import Compute
from referia.assess.data import CustomDataFrame

DAY = datetime.date(2026, 10, 1)


def flow(tmp_path):
    return {
        "base_directory": str(tmp_path),
        "input": {
            "type": "local",
            "index": "name",
            "base_directory": str(tmp_path),
            "data": [{"name": "a", "x": 1}, {"name": "b", "x": 2}],
            "compute": {
                "function": "render_liquid",
                "field": "read",
                "args": {"template": "{{ d }}", "d": "{{ run_date }}"},
            },
        },
        "cache": {
            "type": "csv",
            "index": "name",
            "filename": "cache.csv",
            "directory": str(tmp_path),
            "columns": ["checked", "day"],
        },
        "compute": [
            {
                "function": "render_liquid",
                "field": "checked",
                "args": {"template": "{{ d | date: '%d/%m/%Y' }}"},
                "row_args": {"d": "run_date"},
            },
            {"function": "today", "field": "day"},
        ],
    }


def test_flows_read_the_run_date(tmp_path):
    data = CustomDataFrame.from_flow(flow(tmp_path), run_date=DAY)
    assert type(data.compute) is Compute
    data.compute.run_all(data)
    result = data.to_pandas()
    assert list(result["read"]) == ["2026-10-01"] * 2
    assert list(result["checked"]) == ["01/10/2026"] * 2
    assert [str(value) for value in result["day"]] == ["2026-10-01"] * 2


def test_each_entry_point_passes_it_on():
    assert Compute({}, run_date=DAY).run_date == DAY
    assert Compute.from_flow({}, run_date=DAY).run_date == DAY
    assert CustomDataFrame.compute_from_flow({}, run_date=DAY).run_date == DAY


def test_from_flow_does_not_choose_a_date(tmp_path):
    """Commands and pages choose it, so that a missing date is not hidden (CIP-0046)."""
    assert Compute({}).run_date is None
    with pytest.raises(ValueError, match="the run has no date"):
        CustomDataFrame.from_flow(flow(tmp_path))
