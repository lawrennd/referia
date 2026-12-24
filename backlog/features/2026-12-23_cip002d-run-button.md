---
id: "2026-12-23_cip002d-run-button"
title: "RunButton widget: dry-run confirmation, background runner and status polling"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-23"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-23_cip002d-referia-run-cli"
related_cips:
  - "002D"
---

# Task: `RunButton` widget: dry-run confirmation, background runner and status polling

## Description

Add the `RunButton` review widget and web routes so a reviewer can launch a
pipeline run from a study page:

1. Clicking `RunButton` first computes and displays the dry-run summary (stages,
   computes, row counts, external calls) and asks for confirmation.
2. Confirming spawns the `referia.assess.runner` engine in a detached child
   process (holding the shared study-root lock and writing structured progress
   to a status file) so closing the browser tab does not abort the run.
3. An HTMX polling endpoint renders current stage, rows completed, and failures
   from the status file until completion, while the run marker refreshes cached
   pages automatically.

## Acceptance Criteria

- [x] `RunButton` is registered in `_NON_FIELD_TYPES`, rendered in `referia/web/render.py`, and accepted by `referia check`.
- [x] Initial click shows dry-run counts and requires explicit confirmation before starting any compute.
- [x] Confirmed run executes in a separate process using the shared study-root lock and run marker; a second run from CLI or browser is refused while active.
- [x] Status polling endpoint reports active stage, row progress, completion, and failures, and stops polling once the run finishes.
- [x] After completion, open pages serve the updated store data without server restart.
- [x] Render and route tests cover dry-run preview, confirmation, active-lock refusal, progress polling, and cache invalidation.

## Implementation Notes

Work in a worktree. Pass candidate compute settings (`compute_profile` and
`candidate_paths` from `app_state`) explicitly to the spawned runner process,
never from page YAML (preserving CIP-002A's escalation guard).

## Related

- CIP: 002D
- CIP: 002A

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

### 2026-12-24

Completed in [#134](https://github.com/lawrennd/referia/pull/134). The routes in `referia/web/run_routes.py` are POST only, read the button's settings from the config on the server, and accept a `run_id` only if it matches the active or recorded run. Errors go to the server log rather than the page. Route and render tests are in `tests/test_cip002d_pipeline_run.py`.
