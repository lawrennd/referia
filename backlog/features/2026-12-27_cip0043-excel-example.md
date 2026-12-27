---
id: "2026-12-27_cip0043-excel-example"
title: "Add an Excel example with two reviewers and a reconciling stage"
category: "features"
status: "Proposed"
priority: "Low"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-independent-scores"
  - "2026-12-27_cip0043-unsaved-score-ownership"
  - "2026-12-27_cip0043-machine-reviewers"
related_cips:
  - "0043"
---

# Task: Add an Excel example with two reviewers and a reconciling stage

## Description

Provide a small example study: two reviewers score records in a workbook, and a later
stage writes an agreed mark.

## Acceptance Criteria

- [ ] The example runs from a clean checkout and uses invented data
- [ ] It has a per-reviewer field, a shared field and a machine reviewer
- [ ] The reconciling stage reads the independent and revised scores, and leaves the originals unchanged
- [ ] The documentation covers the Excel limits: one sheet, lost formatting, and edits in the workbook bypassing the gate

## Implementation Notes

The reconciling stage can name `Score_r1` and `Score_r2` directly. A reader giving one row
per record and reviewer would be a separate task in lynguine.

## Related

- CIP: 0043 (step 7)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
