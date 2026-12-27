---
id: "2026-12-26_cip0035-compute-by-index"
title: "Run pre- and post-computes for a named record"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_cip0035-read-by-index"
related_cips:
  - "0035"
---

# Task: Run pre- and post-computes for a named record

## Description

Replace the compute hooks triggered by `set_index` with explicit calls for a
named record, and remove the last `set_index()` calls from `referia/web`
(CIP-0035, Phase 3).

## Acceptance Criteria

- [ ] Opening a record runs its pre-computes once
- [ ] Post-computes run after a successful write and on Save
- [ ] No `set_index()` call remains in `referia/web`
- [ ] Studies that declare `postcompute` have been checked against the new timing

## Implementation Notes

Blocked by lynguine CIP-0040. The new post-compute timing is a behaviour change
and needs a decision before work starts.

## Related

- CIP: 0035 (Phase 3)
- lynguine CIP-0040

## Progress Updates

### 2026-12-26

Task created with Proposed status.
