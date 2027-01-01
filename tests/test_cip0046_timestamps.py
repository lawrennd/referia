"""Created and modified times are in UTC, and are never the run date (CIP-0046)."""

from __future__ import annotations

import datetime as dt
import time
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from referia.assess import review
from referia.assess.web_review import WebReviewer
from referia.util import dates

CONFIG = """\
referia_config_version: 2
input: {type: csv, filename: items.csv, index: Name}
output: {type: csv, filename: out.csv, index: Name, columns: [note]}
review:
- {type: Textarea, field: note}
"""
OLD = pd.Timestamp("2026-07-01 09:30:00")


@pytest.fixture(autouse=True)
def far_from_utc(monkeypatch):
    """A computer several hours behind UTC, so that local time is plainly different."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _is_now(value) -> bool:
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    return abs(pd.Timestamp(value) - now) < pd.Timedelta(minutes=2)


@pytest.fixture
def study(tmp_path):
    (tmp_path / "_referia.yml").write_text(CONFIG)
    (tmp_path / "items.csv").write_text("Name,x\na,1\nb,2\n")
    # As an earlier version left it: local time, with no zone.
    (tmp_path / "out.csv").write_text(
        f"Name,note,note_modified,note_created\na,old,{OLD},{OLD}\n"
    )
    return tmp_path


def test_a_page_writes_them_in_utc_even_with_an_old_run_date(study):
    page = WebReviewer("_referia.yml", str(study), run_date=dt.date(2025, 3, 4))
    page.set_index("b")
    page.set_value("note", "new")
    page.save_flows()

    stored = pd.read_csv(study / "out.csv", index_col="Name")
    for column in ("note_modified", "note_created"):
        assert _is_now(stored.at["b", column]), stored
    # The row that nobody changed keeps its times.
    assert pd.Timestamp(stored.at["a", "note_modified"]) == OLD
    assert pd.Timestamp(stored.at["a", "note_created"]) == OLD


def test_changing_an_old_value_keeps_when_it_was_created(study):
    page = WebReviewer("_referia.yml", str(study))
    page.set_index("a")
    page.set_value("note", "changed")
    page.save_flows()
    stored = pd.read_csv(study / "out.csv", index_col="Name")
    assert _is_now(stored.at["a", "note_modified"])
    assert pd.Timestamp(stored.at["a", "note_created"]) == OLD


def test_the_notebook_reviewer_writes_them_in_utc():
    reviewer = MagicMock()
    reviewer._interface = {"modified_suffix": "modified", "created_suffix": "created"}
    reviewer.get_column.return_value = "note"
    with patch.object(review.data, "empty", return_value=True):
        review.Reviewer.value_updated(reviewer)
    written = [call.args[0] for call in reviewer.set_value.call_args_list]
    assert len(written) == 2
    assert all(_is_now(value) for value in written), written


def test_the_time_has_no_zone_like_those_already_stored():
    now = dates.utc_timestamp()
    assert now.tzinfo is None
    assert _is_now(now)
