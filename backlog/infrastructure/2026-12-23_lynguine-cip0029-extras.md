---
id: 2026-12-23_lynguine-cip0029-extras
title: Adapt to lynguine CIP-0029 slim dependencies (wget, gsheets, fake)
status: Completed
priority: High
created: '2026-12-23'
last_updated: '2026-12-23'
related_cips: []
tags:
- dependencies
- lynguine
- packaging
owner: lawrennd
category: infrastructure
---

# Task: Adapt to lynguine CIP-0029 slim dependencies

## Description

lynguine CIP-0029 (lynguine PR #127) removed `wget` and `pyzmq` from lynguine's core dependencies and moved the Google Sheets packages to `lynguine[gsheets]`. referia tracks lynguine `main`, so it must stop relying on what it used to get transitively.

## Acceptance Criteria

- [x] `referia/util/misc.py` no longer imports `wget` (the import was unused; `wget` was never declared)
- [x] `pyproject.toml` requests `lynguine[documents,parquet,gsheets,fake]`, so Google Sheets keeps working on Linux (only macOS declared `gspread-pandas` directly)
- [x] `pyzmq` needs no change: it still arrives through `jupyter`
- [x] `uv.lock` refreshed to lynguine `9c0a179f`; `wget` removed from the lock
- [x] Test suite passes in a fresh environment (1588 passed, 21 skipped, 19 xfailed, 3 xpassed)

## Implementation Notes

`fake` is declared because referia tests use `type: fake`. `mimesis` is still a lynguine core dependency, so the extra is currently a no-op that makes the need explicit for when it leaves core.

Noticed but not changed: `referia/config/interface.py` sets `GSPREAD_AVAILABILE=False` (typo; the name is `GSPREAD_AVAILABLE`), so the flag stays `True` when `gspread_pandas` is missing. Nothing else reads it.

## Related

- lynguine CIP-0029, lynguine PR #127

## Progress Updates

### 2026-12-23

Completed.
