---
id: "2026-12-25_populate-batch-registry-scope"
title: "Resolve the compute registry once per run_populate_batch"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-25"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: "lawrennd/lynguine#145"
dependencies: []
related_cips:
  - "002B"
---
# Task: Resolve the compute registry once per run_populate_batch

## Description

lynguine `Compute.prep` rebuilt the compute registry (access, vongole-admitted
and candidate entries) twice for each entry on each row. lynguine PR #146
adds `Compute.function_list_scope()`, which builds it once, and opens it in
`run` and `run_all`.

`WebReviewSession.run_populate_batch` (CIP-002B) calls `compute.plan`
directly for every row, outside `run`, so it does not get the snapshot and
still rebuilds the registry twice per row and entry.

## Acceptance Criteria

- [ ] `run_populate_batch` wraps its entry and row loops in `compute.function_list_scope()`
- [ ] Works with lynguine versions without the scope (fall back to no scope), or
      the minimum lynguine version is raised
- [ ] A test counts registry builds per batch
- [ ] Populate-all timing on a review of at least 500 rows recorded before and after

## Implementation Notes

Depends on lynguine PR #146 being merged and released. The scope is a context
manager on the compute engine; nested scopes reuse the outer snapshot, so the
call is safe even if `run` is reached from inside the batch.

## Related

- CIP: 002B
- lynguine issue #145, lynguine PR #146

## Progress Updates

### 2026-12-25

Task created (Proposed) as a follow-up to lynguine #145.
