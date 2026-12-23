---
id: "2026-12-23_cip002d-shared-populate-runner"
title: "Shared populate runner: extract batch loop from web routes into runner.py"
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
  - "002B"
---

# Task: Shared populate runner: extract batch loop from web routes into `runner.py`

## Description

Extract populate-all row classification, batching, concurrency dispatch,
`refresh_if` handling, and post-batch flushing out of
`referia/web/routes.py::_run_populate_all_and_respond` into a new module
`referia/assess/runner.py`. Route `_run_populate_all_and_respond` through the
shared helper so web populate-all and headless pipeline runs share one
implementation.

## Acceptance Criteria

- [x] `referia/assess/runner.py` owns candidate row selection (`skip_filled`, `skip_empty`, `refresh_if` ticked rows, `once`), batch execution (`run_populate` / `run_populate_batch`), `refresh_if` clearing on success, and batch flushing.
- [x] Headless caller can run all rows of a `PopulateButton` across `index_list()` (ignoring session UI filters) while web populate-all continues to run one batch over `working_indices()`.
- [x] Dry-run inspection helper counts rows that would run (including filled rows whose `refresh_if` checkbox is ticked) and identifies external-effect computes without executing them.
- [x] All existing `populate-all` and `run_populate_batch` route/reviewer tests pass unchanged.

## Implementation Notes

Work in a worktree. Keep HTML progress-chip rendering in `referia/web/routes.py`;
`runner.py` should return structured batch/step counts and have no FastAPI
dependency.

## Related

- CIP: 002D
- CIP: 002B

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

Completed: Added FastAPI-free `referia/assess/runner.py` (`run_populate_step_batch`, `run_populate_all_rows`, `plan_populate_button`, and external-effect inspection) and routed `referia/web/routes.py::_run_populate_all_and_respond` and `referia/web/render.py` predicates through it.
