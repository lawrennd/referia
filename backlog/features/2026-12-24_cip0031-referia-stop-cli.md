---
id: "2026-12-24_cip0031-referia-stop-cli"
title: "referia stop [--now] command"
category: "features"
status: "In Progress"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0031-stop-after-batch"
  - "2026-12-24_cip0031-stop-now"
related_cips:
  - "0031"
---

# Task: `referia stop`

## Description

Add `referia stop [--now] [--root PATH] [--run-id ID]` to `referia/cli.py`
(CIP-0031, "Command line"). It asks the active run in the study root to stop
after batch, or now with `--now`, prints what it asked for and exits 0. It
exits 2 when there is no matching run. It does not wait for the run to end.

## Acceptance Criteria

- [x] `referia stop` against a live run writes an `after_batch` request and exits 0.
- [x] `referia stop --now` against a live run signals it and exits 0.
- [x] Both exit 2 when no run is active or `--run-id` does not match.
- [ ] The `referia run` docs describe both stops and `referia stop`.

## Implementation Notes

CIP-0031 open question 2 (wait by default, with `--no-wait`) is not part of
this task; keep the command returning straight away unless that is decided.

## Related

- CIP: 0031 (Implementation Plan steps 5 and 6)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0031 was accepted.

### 2026-12-25

In Progress. `referia stop` and `--now` done and tested, exit codes 0 and 2. Outstanding: `referia run` docs (no page exists yet; deferred to CIP compression).
