---
id: "2026-12-23_cip002c-presence-filter-predicate"
title: "Presence filter: _is_empty_cell and the working_indices branch"
status: "Ready"
priority: "Medium"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002C"
---

# Task: Presence filter: `_is_empty_cell` and the `working_indices` branch

## Description

Add the static method `WebReviewer._is_empty_cell(val, empty_values=())` next
to `_coerce_bool_cell` in `referia/assess/web_review.py`, and a `presence`
branch in `working_indices` that keeps rows whose field is filled or empty
according to the filter state (`any`, `filled`, `empty`). Cells are read
through the existing `_cell` helper so unsaved edits are seen, as with the
other filter types.

## Acceptance Criteria

- [ ] Empty: `None`, float NaN, blank-after-strip strings, strings equal (after strip) to an `empty_values` entry, and zero-length `list` / `tuple` / `dict` / `set` / numpy array.
- [ ] Filled: everything else, including `0`, `0.0` and `False`.
- [ ] `any` (the default) leaves the working set unchanged.
- [ ] `filled` and `empty` partition the rows; together they equal the unfiltered set.
- [ ] Unit tests cover each case above, plus a small frame mixing lists, blank strings, NaN, sentinels and zeros.
- [ ] Unknown filter `type` strings still fall through to categorical.

## Implementation Notes

Work in a worktree; the live `/Users/neil/lawrennd/referia` checkout serves
`referia serve` on port 8002. Existing filter tests are in
`tests/test_web_reviewer.py`.

## Related

- CIP: 002C

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002C was accepted.
