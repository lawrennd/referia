---
id: "2026-12-28_compute-failure-notice-not-shown"
title: "Status bar never warns that a compute failed"
status: "Completed"
priority: "Medium"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "bugs"
related_cips: ["0044"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- compute
- web
---

# Task: Show the warning when a compute fails

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

When a pre-compute fails, the web app should show "A precompute step failed. See server
log." in the status bar. It never does. `_precompute_status_html` and
`_note_compute_failure` in `referia/web/routes.py` read `reviewer.compute`, and
`WebReviewer` has no such attribute. The compute object is `reviewer._data._compute`.

The same applies to a top-level `compute:` that fails when a record is opened. The error
is in the server log, and the record is still shown with the value blank.

To reproduce, give a `type: precompute` entry `on_error: empty` and a `row_args` column
that does not exist, then open a record.

## Acceptance Criteria

- [x] A pre-compute that fails gives a warning in the status bar
- [x] A top-level `compute:` that fails when a record is opened does too
- [x] The next record that opens without a failure clears the warning
- [x] The tests use a real `WebReviewer`, not a stand-in with a `compute` attribute

## Implementation Notes

The wording says "precompute step", which would be wrong for a top-level `compute:`.

A list or filter that visits records can also leave notices, which should not be shown for
the record that is open.

## Related

- CIP-0044
- `2026-12-28_top-level-compute-first-record-only`

## Progress Updates

### 2026-12-28

Found while fixing the first-record bug. Reproduced on `main`.

Fixed on `compute-failure-notice`. Correcting the attribute was not enough, because each
run of the compute object clears the notices of the run before. `WebReviewer` now notes
the failures by record as each run ends, and the page takes those of the record it shows.

- The warning is "Some values could not be worked out. See server log." A failed author
  extract keeps its own wording.
- It also appears on a full page load, after a filter moves to another record, and after
  Reload.
- A record that failed while a list visited it gives its warning when it is opened.
- An `inline_list` warns if any of its records failed.
- A pre-compute that raised `KeyError` made the record answer "Index not found" (404). The
  record now opens, with the warning.
- A button that fails under `on_error: empty` still gives no warning. That is not part of
  this task.

Merged in referia PR 206.
