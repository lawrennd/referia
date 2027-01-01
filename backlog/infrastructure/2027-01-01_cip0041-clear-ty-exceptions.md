---
id: "2027-01-01_cip0041-clear-ty-exceptions"
title: "CIP-0041: Clear the ty exceptions list"
status: "Completed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "infrastructure"
related_cips: ["0041"]
github_prs: [253]
owner: "Neil D. Lawrence"
dependencies:
- "2026-12-27_cip0041-ty-gate"
tags:
- backlog
- cip0041
- typing
- ty
---

# Task: CIP-0041 — clear the ty exceptions list

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

The ty gate lists 26 files as exceptions and leaves `template.py` out. With both removed,
ty 1.5.0 reports 302 findings. 113 come from rebinding `log` from a module to a logger,
and 36 from widget classes that are added to `util/widgets.py` when it is imported.

Some of the others are faults that fail when their line runs:

| Where | Problem |
|---|---|
| `system.py`, `move_file` | calls `self.move`, which does not exist, so `move_screen_capture` fails |
| `system.py`, `create_document` and `create_summary_document` | call `create_excel`, which does not exist |
| `system.py`, `copy_file` | fails for a PDF when no `view` is given |
| `assess/review.py`, `compute_onchange` | reads `self.column_name` and `self._system.compute`; neither exists |
| `assess/data.py`, `drop_column` and `filter_rows` | call `isglobal`, which does not exist |
| `assess/data.py`, `generate_subindex` and `_append_row` | call methods that do not exist; nothing calls them |

## Acceptance Criteria

- [x] The exceptions list is gone from `pyproject.toml`, and `uv run ty check` passes
- [x] Each fault in the table that is fixed has a test that fails before the fix
- [x] Each `ty: ignore` names its rule and says why it is needed
- [x] The full test suite passes

## Implementation Notes

- Annotations should not change behaviour.
- The calls in `2026-12-27_legacy-calls-with-wrong-arguments` are corrected at the same
  time, because their `ty: ignore` comments are part of the gate.

## Related

- CIP: 0041 (step 6)
- Backlog: `2026-12-27_cip0041-ty-gate`, `2026-12-27_legacy-calls-with-wrong-arguments`,
  `2026-12-27_retire-unimportable-template-module`

## Progress Updates

### 2027-01-01

Task created.

### 2027-01-01 (implementation)

ty passes with no exceptions list, on macOS and in an environment like the CI job's. The
two unused methods are removed, and Excel documents now raise `NotImplementedError`. Each
new test fails on the old code. Full suite, on `main` at `57ad8bf`: 3,313 passed. Waiting on a PR and CI.

### 2027-01-01 (coverage)

PR 253 passes CI. Tests added for the changed lines that Codecov reported as uncovered.
`_load_allocation` and `_remove_index_duplicates` are removed: nothing calls them, and
they set a read-only property. Full suite with `main` at `bff28c3`: 3,343 passed.

### 2027-01-01 (merged)

PR 253 is merged.
