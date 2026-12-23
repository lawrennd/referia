---
id: "2026-12-23_cip002d-run-lock-and-cache-marker"
title: "Run coordination: study-root lock, page-cache run marker and Save guard"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002D"
---

# Task: Run coordination: study-root lock, page-cache run marker and Save guard

## Description

Implement cross-process coordination between pipeline runs (`referia run` or
`RunButton`) and any running `referia serve` instance on the same study root:

1. A per-study-root lock file refusing concurrent runs (with stale-PID
   detection if a runner process died).
2. A run marker file updated when each stage saves and when the run finishes,
   included in `_get_cached_reviewer`'s cache key so open pages reload fresh
   stores from disk on the next request.
3. A Save guard in the web save routes that refuses Save on stages a live run
   has not yet finished, and rebuilds finished stages from disk before saving.

## Acceptance Criteria

- [x] Acquiring the study-root lock while another live run holds it fails immediately with a clear message naming the active run; dead-PID locks are cleaned up safely.
- [x] `_get_cached_reviewer` invalidates cached `WebReviewer` instances whenever the study-root run marker changes, even when `_referia.yml` / `.md` mtimes are unchanged.
- [x] During an active run, `POST /save` (and root-router `/{config_path}/save`) refuses Save on unfinished stages with a user-visible message naming the run.
- [x] Tests cover concurrent lock refusal, stale-PID recovery, server page-cache refresh after an out-of-process run updates stores, and Save refusal during an active run.

## Implementation Notes

Work in a worktree. Keep runtime lock/status/marker files in a dotfile or
hidden directory under the study root (and ensure `.gitignore` ignores them so
study repositories stay clean).

## Related

- CIP: 002D

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

Completed: Implemented `.referia-run/` lock/marker/status coordination in `referia/assess/runner.py`, wired marker-aware page-cache invalidation and unfinished-stage Save refusal into `referia/web/routes.py`, added `.referia-run/` to `.gitignore`, and verified with unit and route tests.
