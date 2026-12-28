---
id: "2026-12-28_cip0044-check-warnings"
title: "Warn when a compute is in the wrong place"
status: "Completed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "features"
related_cips: ["0044"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- compute
- config
---

# Task: Warn when a compute is in the wrong place

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

This is step 1 of CIP-0044. `referia check` reports computes that break the CIP's rules,
as warnings. The web reviewer logs the same warnings when it loads a configuration.
Nothing about how a review runs changes.

## Acceptance Criteria

- [x] Each rule in CIP-0044 that can be seen in a configuration has a warning
- [x] A warning names the entry, and says where it should go
- [x] Pre-computes that only fill in blanks give no warnings
- [x] Warnings do not change the exit status of `referia check`
- [x] A problem in the check itself never stops a review from opening

## Implementation Notes

- Rule 1 says that an `input:` may not write a column that the source already has. That
  needs the data, so this check cannot see it. It belongs with step 6.
- lynguine does not declare an `effect` for its own functions, such as `render_liquid`
  and `today`. Reporting these as not known would put a warning on every good
  pre-compute, so the check leaves them out.
- `store_status: true` does not exist until step 3, so the warning says that there is
  nothing to change yet.

## Related

- CIP-0044
- `2026-12-28_top-level-compute-first-record-only`

## Progress Updates

### 2026-12-28

CIP-0044 accepted, and work started.

Done on `cip0044-check-warnings`. Tried on 373 surveyed `_referia.yml` files: 126 have
warnings, and none failed to be checked. 22 of them name a function that the default
profile does not have. Most of those are buttons that use a function from before REQ-001B.

Merged in referia PR 203.
