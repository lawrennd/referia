---
id: "2026-12-27_cip0041-undefined-names"
title: "CIP-0041: Fix the undefined names that Ruff reports"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0041"]
github_prs: [181]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- bug
- cip0041
- lint
---

# Task: CIP-0041 — fix undefined names

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

Ruff's `F821` reports 22 undefined names. These fail when their line runs:

| Where | Problem |
|---|---|
| `system.py`, `extract_file` | `subprocess` is not imported |
| `util/text.py`, `word_cloud` | uses `comment_words` instead of `text` |
| `util/misc.py`, `draft_combinator` and `mapping` | `to_camel_case` is not imported |
| `util/widgets.py`, `MyFileChooser` | reads `path` instead of `args["path"]` |
| `assess/data.py`, `_load_series` | logs `errmsg` before setting it |
| `assess/data.py`, `_series_from_regexp_of_field` | formats `err` instead of `source` |
| `assess/review.py`, `DynamicWidgetCluster.from_details` | calls `extract_loop_review`, replaced by `expand_loop_review` in `933069c` |

The rest are in unreachable code, quoted annotations and unused test fixtures.

## Acceptance Criteria

- [x] `ruff check --select F821` passes on `referia` and `tests`
- [x] Each function in the table has a test that fails before the fix
- [x] Each element of an expanded loop keeps its own `element` value
- [x] The full test suite passes

## Implementation Notes

- `expand_loop_review` returns the same dictionary for every element, so they all end
  with the last value. Copy it for each element.
- Delete the unreachable lines rather than repairing them.
- Import `lynguine` under `TYPE_CHECKING` where only an annotation needs it.
- Nothing in `referia/web/` or `web_review.py` changes, so CIP-0040 is not affected.

## Related

- CIP: 0041 (step 1)
- Backlog: `2026-12-27_cip0041-shadowed-definitions`, `2026-12-27_cip0041-ruff-correctness-gate`

## Progress Updates

### 2026-12-27

Task created.

### 2026-12-27 (implementation)

All 22 fixed. `tests/test_cip0041_undefined_names.py` has eight tests, which all failed
before the fixes. A separate loop-widget fault is recorded in
`2026-12-27_loop-widget-refresh-fails`.
