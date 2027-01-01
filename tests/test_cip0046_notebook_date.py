"""The notebook tools give their flow a date (CIP-0046)."""

from __future__ import annotations

import datetime as dt
import json

import pytest
import yaml

import referia.data
import referia.display
from referia.util import dates

DAY = dt.date(2026, 10, 1)
EARLIER = dt.date(2025, 3, 4)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(dates, "utc_today", lambda: DAY)


@pytest.fixture(params=["Data", "Scorer"])
def load(request, tmp_path):
    """Load a flow that uses ``run_date``, and return the date that it got."""
    (tmp_path / "items.json").write_text(json.dumps([{"id": "r1"}]))

    def _load(own=None, **kwargs) -> str:
        config = {
            "referia_config_version": 2,
            "input": {
                "type": "json", "filename": "items.json", "directory": str(tmp_path),
                "index": "id",
                "compute": {"field": "day", "function": "render_liquid",
                            "args": {"template": "{{ d }}", "d": "{{ run_date }}"}},
            },
            "review": [{"type": "Textarea", "field": "note"}],
            "output": {"type": "csv", "filename": "out.csv", "directory": str(tmp_path),
                       "index": "id", "columns": ["note"]},
        }
        if own:
            (tmp_path / "p.yml").write_text(yaml.safe_dump([{"index": "p", "run_date": own}]))
            config["parameters"] = {"type": "yaml", "filename": "p.yml", "index": "index",
                                    "directory": str(tmp_path), "select": "p"}
        (tmp_path / "_referia.yml").write_text(yaml.safe_dump(config))
        if request.param == "Data":
            data = referia.data.Data(directory=str(tmp_path), **kwargs)
        else:
            data = referia.display.Scorer(directory=str(tmp_path), **kwargs)._data
        return str(data.to_pandas()["day"].iloc[0])

    return _load


def test_the_flow_gets_todays_date(load):
    assert load() == "2026-10-01"


def test_an_earlier_date_can_be_given(load):
    assert load(run_date=EARLIER) == "2025-03-04"


def test_a_flow_keeps_its_own_date(load):
    assert load(own="2024-05-06", run_date=EARLIER) == "2024-05-06"


def test_data_that_is_already_loaded_keeps_its_date(load, tmp_path):
    load()
    data = referia.data.Data(directory=str(tmp_path), run_date=EARLIER)
    scorer = referia.display.Scorer(data=data, directory=str(tmp_path), run_date=DAY)
    assert scorer._data is data
    assert scorer._data.compute.run_date == EARLIER
