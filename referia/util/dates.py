"""The date that referia gives to runs, and the time that it stamps on values (CIP-0046)."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

import pandas as pd

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def utc_today() -> date:
    """Today's date in UTC. Call it as ``dates.utc_today()``, so that tests can replace it."""
    return datetime.now(timezone.utc).date()


def utc_timestamp() -> pd.Timestamp:
    """The time now in UTC, for a ``_created`` or ``_modified`` column.

    It has no zone, because those columns have none. Values stored before CIP-0046
    are in local time.
    """
    return pd.to_datetime(datetime.now(timezone.utc).replace(tzinfo=None))


def parse_iso_date(text: str) -> date:
    """Return the date written ``YYYY-MM-DD``; anything else is a ``ValueError``."""
    if not _ISO_DATE.fullmatch(text):
        raise ValueError(f"{text!r} is not a date written YYYY-MM-DD")
    return date.fromisoformat(text)
