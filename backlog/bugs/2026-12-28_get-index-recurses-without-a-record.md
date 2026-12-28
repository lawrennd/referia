---
id: "2026-12-28_get-index-recurses-without-a-record"
title: "get_index never returns when no record is chosen"
status: "Proposed"
priority: "Medium"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "bugs"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- focus
---

# Task: Let get_index choose a record when there is none

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

`CustomDataFrame.get_index` is meant to choose the first record when none is chosen. It
calls `set_index`, which calls `get_index` first, so the two call each other until
Python raises `RecursionError`.

To reproduce, create an empty frame, call `add_row(index="r1")`, then `get_index()`.
Reading or writing a cell then fails in the same way.

## Acceptance Criteria

- [ ] `get_index` on a frame with records and none chosen returns the first
- [ ] The first record's pre-computes run once, and no post-computes run
- [ ] A test starts from an empty frame and adds a record

## Implementation Notes

`set_index` could read `self._index` instead of calling `get_index`.

## Related

- Found while working on `2026-12-28_lynguine-cip0040-overrides`

## Progress Updates

### 2026-12-28

Task created.
