---
id: "2026-12-27_cip0043-machine-reviewers"
title: "Record machine scores against the right reviewer"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-resolve-field"
  - "2026-12-27_cip0038-run-launched-by"
related_cips:
  - "0043"
---

# Task: Record machine scores against the right reviewer

## Description

Write a compute's score to the column of the reviewer who launched it, or to a machine
reviewer's column when the compute names one.

## Acceptance Criteria

- [ ] A populate launched by one reviewer writes only to their column
- [ ] A compute with `reviewer: llm` always writes to the `llm` column
- [ ] `referia run` stops before any compute if a reviewer is needed and not given
- [ ] `referia run --reviewer LABEL` supplies one, and an unknown label is an error
- [ ] Row records include the reviewer, so one reviewer's record does not replace another's

## Implementation Notes

CIP-0030 keeps the latest record for each index and compute, so the reviewer has to
become part of that key. Records written before this have no reviewer and must still load.

## Related

- CIP: 0043 (step 6)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
