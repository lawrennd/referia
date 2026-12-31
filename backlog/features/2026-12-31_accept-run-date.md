---
id: "2026-12-31_accept-run-date"
title: "Accept a run date in referia's Compute and from_flow"
status: "In Progress"
priority: "High"
created: "2026-12-31"
last_updated: "2026-12-31"
category: "features"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- lynguine
- dates
---

# Task: Accept a run date in referia's Compute and from_flow

## Description

lynguine CIP-0044 lets an application give a run its date (lynguine PR 197). Flows read it as
the constant `run_date`. lynguine's `Compute` and `CustomDataFrame` take it as an optional
argument, so referia's versions must take it too and pass it on.
`test_method_signature_validation` checks this for `Compute`.

## Acceptance Criteria

- [x] `Compute`, `CustomDataFrame.from_flow` and `CustomDataFrame.compute_from_flow` take an optional `run_date`, and pass it on only when it is given
- [x] Main computes, store computes and `today` get the date
- [ ] `uv.lock` uses a lynguine that has `run_date`

## Implementation Notes

`uv.lock` holds lynguine at one commit, so nothing fails in referia until the lock is
updated. Once lynguine PR 197 is merged, update it on this branch:
`uv lock --upgrade-package lynguine`. Until then the new tests and
`test_method_signature_validation` fail with the locked version.

Not part of this task: choosing the date for each run and recording it. Until referia does
that, a flow that uses `run_date` fails to load unless the caller gives the date or the flow
sets its own.

## Related

- lynguine CIP-0044

## Progress Updates

### 2026-12-31

Task created. The arguments and tests are done, and tested against lynguine PR 197.
