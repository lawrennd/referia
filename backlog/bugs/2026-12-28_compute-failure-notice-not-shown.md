---
id: "2026-12-28_compute-failure-notice-not-shown"
title: "Status bar never warns that a compute failed"
status: "Proposed"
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

- [ ] A pre-compute that fails gives a warning in the status bar
- [ ] A top-level `compute:` that fails when a record is opened does too
- [ ] The next record that opens without a failure clears the warning
- [ ] The tests use a real `WebReviewer`, not a stand-in with a `compute` attribute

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
