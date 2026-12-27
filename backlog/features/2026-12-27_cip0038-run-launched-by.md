---
id: "2026-12-27_cip0038-run-launched-by"
title: "Record who launched each run"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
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

- [ ] Runs from the command line, `RunButton` and page buttons all record `launched_by`
- [ ] `RunButton` passes the user to the process it starts
- [ ] `referia provenance` shows the launcher
- [ ] Runs without the field show `unknown`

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
