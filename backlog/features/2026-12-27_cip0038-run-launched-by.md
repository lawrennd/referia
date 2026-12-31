---
id: "2026-12-27_cip0038-run-launched-by"
title: "Record who launched each run"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-31"
owner: "Neil Lawrence"
github_issue: ""
github_prs: [218]
dependencies: []
related_cips:
  - "0038"
  - "0030"
---

# Task: Record who launched each run

## Description

Add `launched_by` to `run.yml`, using the local identity: a configured name, else the
operating system user (CIP-0038, step 3). Runs made before this can never be filled in,
so this is worth doing ahead of the session work.

## Acceptance Criteria

- [x] Runs from the command line, `RunButton` and page buttons all record `launched_by`
- [x] `RunButton` passes the user to the process it starts
- [x] `referia provenance` shows the launcher
- [x] Runs without the field show `unknown`

## Implementation Notes

`RunRecord.__init__` in `referia/assess/run_record.py` builds the summary.
`spawn_run_process` in `referia/web/run_routes.py` starts the `RunButton` process with a
copy of the server's environment. Until sessions exist, the page's user is the local
identity of the server. Row records already hold `run_id`, so they need no change.

## Related

- CIP: 0038 (step 3), 0030
- Requirement: REQ-001C

## Progress Updates

### 2026-12-27

Task created with Proposed status.

### 2026-12-31

Done on branch `cip0038-launched-by`, with tests in `tests/test_cip0038_launched_by.py`.

- The configured name is the environment variable `REFERIA_ACTOR`. If neither it nor the
  operating system user is known, the run still goes ahead and shows `unknown`.
- `RunButton` passes the name with a hidden `--launched-by` option. `_request_user` in
  `referia/web/run_routes.py` is the one place to change when sessions exist.
- `referia provenance` lists the launchers of each group of rows. The same settings run by
  two people stay one group, so the mixed-settings warning is unaffected.
- `launched_by` can reveal a user name if `_runs/` is committed to a public repository.
  `REFERIA_ACTOR` can give a pseudonym instead, but that is not enough by itself: `run.yml`
  already held full paths, which often include the user name. See
  `2026-12-31_run-records-store-full-paths`.
