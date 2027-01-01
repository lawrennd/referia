---
id: "2026-12-27_legacy-calls-with-wrong-arguments"
title: "Older code calls functions with the wrong arguments"
status: "Completed"
priority: "Low"
created: "2026-12-27"
last_updated: "2027-01-01"
category: "bugs"
related_cips: ["0041"]
github_prs: [253]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- bug
- typing
---

# Task: Fix older calls that pass the wrong arguments

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

ty reports calls that do not match the function they call. Each would raise `TypeError`
if it ran:

| Where | Problem |
|---|---|
| `assess/compute/__init__.py`, `Compute.preprocess` (two calls) | `self.prep(compute)` leaves out `data` |
| `assess/review.py`, `nodes` | `Reviewer(...)` is given `directory`, which it does not accept |

`nodes` has a second fault: its local `data = {}` hides the `data` module that the next
lines use. Nothing in the repository calls it.

`CustomDataFrame.preprocess` also calls `self.compute.preprocess(data=self)` without the
`interface` that `Compute.preprocess` requires. ty cannot see that one.

`assess/data.py` is reported for `df.set_index(..., inplace=True)`, where ty takes `df`
to be a `CustomDataFrame`. Check whether it can be.

## Acceptance Criteria

- [x] Each call is corrected, or the unused function is removed
- [x] A test covers `Compute.preprocess` with a `preprocessor` entry
- [x] The matching `ty: ignore` comments are gone

## Implementation Notes

Check notebooks before removing `nodes`.

## Related

- CIP: 0041
- Backlog: `2026-12-27_cip0041-ty-gate`

## Progress Updates

### 2026-12-27

Task created from ty's findings and a reading of the code. The failures have not been
reproduced.

### 2027-01-01

Fixed with `2027-01-01_cip0041-clear-ty-exceptions`. `Compute.preprocess` passes `data` to
`prep`, and `CustomDataFrame.preprocess` passes its interface. Two more faults in the
filter step are fixed: a list of filters was skipped, and it called `filter_row` instead
of `filter_rows`. `nodes` is removed from `review.py`; no notebook uses it. The
`set_index` call was correct, because `df` is a pandas data frame there.
