---
id: "2026-12-27_cip0040-split-directory-listing"
title: "Move config discovery and listings out of routes.py"
category: "infrastructure"
status: "Completed"
priority: "Medium"
created: "2026-12-27"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0040-split-reviewer-cache"
related_cips:
  - "0040"
---

# Task: Move config discovery and listings out of routes.py

## Description

Create `web/directory.py` for config discovery, metadata, filters, and the
directory and variant listings (CIP-0040, step 3).

## Acceptance Criteria

- [x] The move check passes
- [x] Existing imports from `referia.web.routes` still work
- [x] Patch targets in the tests point at the new module
- [x] The new module does not import `referia.web.routes`
- [x] The full test suite passes

## Implementation Notes

This group needs only the escaping helper, the parse-failure tooltip and a logger,
so it is the cleanest of the moves. `_PARSE_FAIL_TOOLTIP` is used nowhere else and
can move with it.

## Related

- CIP: 0040 (step 3)
- Prepares for CIP-0038

## Progress Updates

### 2026-12-27

Task created with Proposed status.

### 2027-01-01

Added `web/directory.py`. No test patched a name that moved.
