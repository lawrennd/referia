---
id: "2027-01-01_cip0041-unused-code"
title: "Check for unused imports and variables"
category: "infrastructure"
status: "In Progress"
priority: "Low"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
dependencies:
  - "2026-12-27_cip0040-split-record-documents"
related_cips:
  - "0041"
tags:
- backlog
- lint
---

# Task: Check for unused imports and variables

## Description

Turn on Ruff's `F401` (unused imports), `F541` (f-strings with nothing to fill in) and
`F841` (unused variables), and clear what they report (CIP-0041, step 5).

## Acceptance Criteria

- [ ] The three rules are on in `pyproject.toml`, and CI passes
- [ ] Imports kept for other code are marked, with the reason
- [ ] No automatic fix is applied to a module that looks names up at run time
- [ ] An unused variable that points to a fault has its own backlog task

## Implementation Notes

`extract_widget` in `assess/review.py` finds widget classes with `globals()`, so its imports
look unused and are not. Check notebooks in other repositories before removing a name from
`referia/display.py`.

## Related

- CIP: 0041 (step 5)

## Progress Updates

### 2027-01-01

Task created.
