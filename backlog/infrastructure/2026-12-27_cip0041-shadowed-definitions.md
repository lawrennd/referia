---
id: "2026-12-27_cip0041-shadowed-definitions"
title: "CIP-0041: Restore hidden tests and remove shadowed definitions"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "infrastructure"
related_cips: ["0041"]
github_prs: [181]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- cip0041
- lint
- testing
---

# Task: CIP-0041 — shadowed definitions

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

Ruff's `F811` reports 28 redefinitions.

Three tests share a name with a later test in the same file, so they never run:

| Test | Action |
|---|---|
| `test_extract_widget_with_different_widget_types` | rename the hidden one |
| `test_stateful_widget_set_get_value` | rename the hidden one |
| `test_from_flow_with_valid_settings` | delete the second; the two are identical |

Seventeen reports are pytest fixtures imported from another test module, which is
intended. The others are unused imports hidden by a parameter or method name, a
duplicate fixture and a duplicate method.

## Acceptance Criteria

- [x] `ruff check --select F811` passes on `referia` and `tests`
- [x] The two renamed tests run and pass
- [x] Fixture imports are marked line by line, not by ignoring the rule for a file
- [x] The full test suite passes

## Implementation Notes

- `valid_local_input_compute_settings` and `local_name_inputs` in
  `test_assess_data.py` are unused and use undefined names. The working version is in
  `test_assess_data_compute.py`. Delete them.
- Check that each module still imports on its own after an unused import is removed.

## Related

- CIP: 0041 (step 1)
- Backlog: `2026-12-27_cip0041-undefined-names`, `2026-12-27_cip0041-ruff-correctness-gate`

## Progress Updates

### 2026-12-27

Task created.

### 2026-12-27 (implementation)

Both renamed tests pass. The seventeen fixture imports are marked with `# noqa: F811`.
Full suite: 2,276 passed.
