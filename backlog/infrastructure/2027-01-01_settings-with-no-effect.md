---
id: "2027-01-01_settings-with-no-effect"
title: "Remove or repair two settings that have no effect"
category: "infrastructure"
status: "Proposed"
priority: "Low"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
dependencies: []
related_cips:
  - "0041"
tags:
- backlog
- cleanup
---

# Task: Remove or repair two settings that have no effect

## Description

- `Reviewer(viewer_inherit=...)` in `assess/review.py` documents that it chooses whether
  the viewer inherits its parent's. It only set two variables that nothing read.
- `GSPREAD_AVAILABLE` in `config/interface.py` is always true. When the import fails, the
  code sets `GSPREAD_AVAILABILE`, a misspelling. Nothing reads either name.

## Acceptance Criteria

- [ ] Each is either removed, or repaired and tested

## Implementation Notes

Check notebooks for `viewer_inherit` before removing it. CIP-0018 may already cover what it
was for.

## Related

- Found by Ruff in CIP-0041, step 5

## Progress Updates

### 2027-01-01

Task created.
