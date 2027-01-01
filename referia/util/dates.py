"""The date that referia gives to runs (CIP-0046)."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def utc_today() -> date:
    """Today's date in UTC. Call it as ``dates.utc_today()``, so that tests can replace it."""
    return datetime.now(timezone.utc).date()


def parse_iso_date(text: str) -> date:
    """Return the date written ``YYYY-MM-DD``; anything else is a ``ValueError``."""
    if not _ISO_DATE.fullmatch(text):
        raise ValueError(f"{text!r} is not a date written YYYY-MM-DD")
    return date.fromisoformat(text)
