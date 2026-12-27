---
id: "2026-12-27_cip0043-resolve-field"
title: "Resolve a per-reviewer field to the current reviewer's column"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-reviewer-columns"
  - "2026-12-27_cip0038-run-launched-by"
related_cips:
  - "0043"
---

# Task: Resolve a per-reviewer field to the current reviewer's column

## Description

In pages, templates and computes, let `Score` mean the current reviewer's own column,
and `Score_r2` name another reviewer's.

## Acceptance Criteria

- [ ] Two reviewers score one record, both values are stored and neither sees a conflict
- [ ] A shared field on the same page still reports a conflict
- [ ] A value derived from a per-reviewer field is written to that reviewer's column
- [ ] Someone not on the list can edit shared fields but not per-reviewer ones
- [ ] Without an identity, per-reviewer fields cannot be edited and others' scores are not shown

## Implementation Notes

Local identity is enough to start. Several people at once also need the CIP-0039
sessions and journal. Until the gate task is done, other reviewers' columns must not be
shown at all, which is what `never` means.

## Related

- CIP: 0043 (step 2)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
