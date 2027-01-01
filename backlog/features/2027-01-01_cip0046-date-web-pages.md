---
id: "2027-01-01_cip0046-date-web-pages"
title: "Give web pages a date that moves on each day"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0046"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0046-date-each-run"]
tags:
- backlog
- dates
- web
- catalog
---

# Task: Give web pages a date that moves on each day

## Description

A page takes the date when it loads its data, and keeps the data until a file changes. If
`referia serve` runs overnight, the Today view can go on showing what was due yesterday. Pages also
give no `run_date` to their flows. This task is step 2 of CIP-0046.

## Acceptance Criteria

- [x] A test first shows the fault: the Today view is out of date on the day after it loaded
- [x] A page supplies today's UTC date when it loads or reloads
- [x] When a page is opened or refreshed on a new day, it reloads with the new date, if nothing is unsaved
- [x] With something unsaved, the page keeps its date and its edits
- [x] Pressing a button does not change the date
- [x] Both ways of serving do this: a single config, and a folder of them
- [x] A populate that is started from a page, for one row or for all, records the page's date in its `run.yml`
- [x] Relative filters such as `today-30d` use the UTC date, so that they agree with the Today view

## Implementation Notes

`WebReviewer.refresh_if_stale` already reloads a page when its data files have changed and nothing
is unsaved. `_refresh_stale_reviewer` in `referia/web/routes.py` calls it. The new date belongs with
that check.

A populate-all can continue over several requests under one run id. Its record must have one date.

Relative filters are worked out in `resolve_relative_date`, which falls back to the local date.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.

Done. The first test failed on the code before the change: on the day after the page loaded, the
Today view still listed the day before's item.

- A page's filters were also worked out once and kept. Those that still have their relative default
  now move with the page. Filters that the user chose stay as they are.
- The Reload button loads the data again, so it takes the new date. No other button does.
- If the page moves to a new day part-way through a populate-all, the first record is closed as
  stopped and the rest is a new run, because a record has one date.
