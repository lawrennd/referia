---
id: "2026-12-23_cip002d-execute-key-and-check"
title: "Stage execute key: exclude from inheritance and validate in referia check"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002D"
---

# Task: Stage `execute` key: exclude from inheritance and validate in `referia check`

## Description

Support the top-level `execute:` list of `PopulateButton` field names on stage
configs. Ensure `execute` is never inherited from a parent config (even if a
child omits `ignore` or lists `reuse`), and teach `referia check` to report
any `execute` entry that does not match a `PopulateButton` field in that
stage's `review` specs (or non-list / non-string `execute` declarations).

## Acceptance Criteria

- [x] `referia/config/interface.py::_process_parent` never copies `execute` from parent to child (alongside `viewer` / default-ignored keys; reject or strip `execute` from `reuse` / `append`).
- [x] Helper on `WebReviewer` / `Interface` returns the ordered `execute` field list (empty list when absent) and resolves each name to its `PopulateButton` spec.
- [x] `referia check` reports unknown `execute` button names and malformed `execute` values with clear diagnostics and non-zero exit code.
- [x] Unit tests cover inheritance exclusion, nested `Section` / template-expanded `PopulateButton` lookup, and `referia check` pass/fail cases.

## Implementation Notes

Work in a worktree. Remember `PopulateButton` widgets can live inside
collapsible `Section` clusters or template expansions, so button lookup must
walk flattened review specs rather than only top-level `review` entries.

## Related

- CIP: 002D

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

Completed: added `execute` to non-inheritable interface keys, added `Interface.execute_fields()` and `WebReviewer.resolve_execute_specs()`, and taught `referia check` to validate `execute` entries against stage `PopulateButton` specs.
