---
id: "2026-12-27_loop-widget-refresh-fails"
title: "Loop widgets fail to refresh in the Jupyter reviewer"
status: "Proposed"
priority: "Low"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0041"]
owner: "Neil D. Lawrence"
dependencies:
- "2026-12-27_cip0041-undefined-names"
tags:
- backlog
- bug
- jupyter
- widgets
---

# Task: Loop widgets fail to refresh

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

`extract_review` in `assess/review.py` builds a loop with
`LoopWidgetCluster(..., start=..., stop=..., step=...)`. `WidgetCluster` treats extra
keyword arguments as child widgets, so the three numbers are stored as children.
`refresh()` calls `clear_children()`, which calls `.close()` on each child, and an
integer has no `close`.

`details["step"]` is also required there, although `expand_loop_review` treats it as
optional.

Found by reading the code while fixing the undefined name in `from_details`.

## Acceptance Criteria

- [ ] Refreshing a loop widget rebuilds its children
- [ ] A loop without `step` works
- [ ] A test covers both

## Implementation Notes

The web reviewer does not use these classes. Check
`2026-10-11_evaluate-jupyter-display-retirement` before spending time on this.

## Related

- CIP: 0041
- Backlog: `2026-10-11_evaluate-jupyter-display-retirement`

## Progress Updates

### 2026-12-27

Task created.
