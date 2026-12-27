---
id: "2026-12-26_cip0037-populate-off-loop"
title: "Run populate calls without blocking other requests"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_web-writes-use-shared-cursor"
  - "2026-12-26_cip0037-remove-chdir"
related_cips:
  - "0037"
---

# Task: Run populate calls without blocking other requests

## Description

Run `plan` and `apply` on the event loop and `call` in a worker thread, first for
single populate and then for batches. Return a status that polls.

## Acceptance Criteria

- [ ] A record request returns while a populate is waiting
- [ ] A cell edited during a populate keeps the edit, and the job reports a conflict
- [ ] A second populate for the same record and field is refused while one runs
- [ ] Computes that are not parallel-safe run inline and are logged
- [ ] Populate-all keeps its pause and progress behaviour

## Implementation Notes

Also blocked by lynguine CIP-0040, so that `apply` does not move the shared
cursor. `run_routes.py` has a polling pattern to reuse.

## Related

- CIP: 0037 (steps 2 and 3)
- lynguine CIP-0040

## Progress Updates

### 2026-12-26

Task created with Proposed status.
