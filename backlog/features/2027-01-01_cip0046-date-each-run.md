---
id: "2027-01-01_cip0046-date-each-run"
title: "Give each run a date, and record it"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0046"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- dates
- pipeline
- provenance
---

# Task: Give each run a date, and record it

## Description

`referia run` passes no date to the flows that it opens, so a flow that uses `run_date` fails to
load unless it sets its own. `run.yml` does not say which date a result was made with, and a date
that was not recorded cannot be recovered. This task is step 1 of CIP-0046, and comes first for
that reason.

## Acceptance Criteria

- [x] One function gives today's date in UTC, and tests can replace it
- [x] `referia run` takes the date once, when the command starts, and uses it for the plan, every stage and every variant, even if the run passes midnight
- [x] `--run-date YYYY-MM-DD` gives the run another date. One that is not valid is refused before the run lock is taken
- [x] `--dry-run` shows the date
- [x] The date reaches main computes, store computes and `today`
- [x] `run.yml` has `run_date` next to `started_at`. A stage whose flow sets its own `run_date` records that date in its own entry
- [x] An older `run.yml` with no date still loads, and the date shows as not recorded
- [x] A new day does not change a stage's freshness
- [x] A run started from a `RunButton` has a date, recorded in the same way
- [x] `uv.lock` uses a lynguine that gives the date to computes inside buttons

## Implementation Notes

The date follows the same route as `compute_profile`: `referia/cli.py`, then `plan_run`,
`execute_run` and `open_stage_reviewer` in `referia/assess/pipeline_run.py`, then `WebReviewer`,
which passes it to `CustomDataFrame.from_flow` when it loads and when it reloads.

`RunButton` starts `referia run` as a separate process, so it should need no change.

`from_flow` must still not fill in a date itself. `test_referia_does_not_fill_it_in_yet` in
`tests/test_run_date.py` was written for the time before this task, and has to be reviewed.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.

The code and tests are done. `referia provenance STAGE --index ROW` also shows the date, or that it
was not recorded.

The tests found a fault in lynguine: a compute inside a `PopulateButton` did not get `run_date`
(lynguine task `2027-01-01_run-date-in-application-args`). Seven tests here failed
until `uv.lock` included its fix (lynguine PR 198), and now pass.
