---
id: "2026-12-26_cip0037-safe-store-writes"
title: "Make store writes atomic and locked"
category: "infrastructure"
status: "Proposed"
priority: "Medium"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0037"
---

# Task: Make store writes atomic and locked

## Description

Write stores to a temporary file and replace the original in one step. Hold a
lock per store from the changed-on-disk check through the write.

## Acceptance Criteria

- [ ] A write that fails part way leaves the original intact
- [ ] Two processes saving different cells to one store keep both edits
- [ ] A lock left by a dead process is cleared
- [ ] A lock that cannot be taken gives a clear message, not a hang

## Implementation Notes

Can start at any time. `acquire_run_lock` shows exclusive creation and stale-lock
handling. The atomic write probably belongs in lynguine's writers. Test on
synced folders such as OneDrive, which the `serve` help uses as its example.

## Related

- CIP: 0037 (step 4)

## Progress Updates

### 2026-12-26

Task created with Proposed status.
