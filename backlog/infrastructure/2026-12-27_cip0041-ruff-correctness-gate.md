---
id: "2026-12-27_cip0041-ruff-correctness-gate"
title: "CIP-0041: Add Ruff with a correctness-only gate in CI"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "infrastructure"
related_cips: ["0041", "0040"]
github_prs: [181]
owner: "Neil D. Lawrence"
dependencies:
- "2026-12-27_cip0041-undefined-names"
- "2026-12-27_cip0041-shadowed-definitions"
tags:
- backlog
- cip0041
- lint
- ruff
---

# Task: CIP-0041 — Ruff correctness gate

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

Add Ruff to the dev group and run it in CI, with only the rules that report likely
bugs: syntax errors (`E9`), shadowed definitions (`F811`), undefined or unbound names
(`F821`, `F822`, `F823`) and bare excepts (`E722`).

This should land before the CIP-0040 module split. CIP-0040's move check compares
function bodies, so it would not notice an import left behind. This check would.

## Acceptance Criteria

- [x] `ruff>=0.17.0,<0.18` is in the dev group and `uv.lock`, matching lynguine and vongole
- [x] `uv run ruff check referia tests conftest.py` passes
- [x] CI runs the check in its own Ubuntu job, without waiting for the macOS tests
- [x] Removing an import that a module uses makes the check fail

## Implementation Notes

- The lint job needs only the dev group, not referia's dependencies.
- Do not add `F401`, style rules, mypy or formatting here. They are later steps of
  CIP-0041.

## Related

- CIP: 0041 (step 1), 0040
- vongole `2026-12-27_cip000e-ruff-correctness-gate`

## Progress Updates

### 2026-12-27

Task created.

### 2026-12-27 (implementation)

Ruff added to the dev group, `uv.lock` (0.17.8), `pyproject.toml` and a new `lint` job.
Deleting an import from a copy of `web/routes.py` makes the check fail. Waiting on CI.

### 2026-12-27 (CI)

PR 181 passes, with the `lint` job running on Ubuntu.
