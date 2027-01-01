---
id: "2027-01-01_cip0041-unused-code"
title: "Check for unused imports and variables"
category: "infrastructure"
status: "Completed"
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

- [x] The three rules are on in `pyproject.toml`, and the lint check passes
- [x] Imports kept for other code are marked, with the reason
- [x] No import is removed automatically from a module that looks names up at run time
- [x] An unused variable that points to a fault has its own backlog task

## Implementation Notes

`extract_widget` in `assess/review.py` finds widget classes with `globals()`, so its imports
look unused and are not. Check notebooks in other repositories before removing a name from
`referia/display.py`.

## Related

- CIP: 0041 (step 5)

## Progress Updates

### 2027-01-01

Task created.

Completed. The three rules reported about 200 findings.

- `F541` was fixed automatically, as it only drops the `f` prefix. Imports in `review.py`,
  `display.py`, `interface.py`, `web_review.py`, `render.py` and `routes.py`, and every unused
  variable, were changed by hand.
- Names that CIP-0040 moved can still be imported from `routes.py` and `web_review.py`. Older
  names in `routes.py` that nothing imported from there were removed.
- In the tests, calls were kept and only the unused name was dropped. Three dictionary lookups
  in `test_compute_mppca.py` became assertions.
- The faults found are recorded in `2027-01-01_pdf-extract-text-ignores-pages` and
  `2027-01-01_settings-with-no-effect`.
