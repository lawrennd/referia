---
id: "2026-12-24_cip0030-row-records"
title: "Per-stage row records from bound compute arguments"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0030-llm-reply-source"
  - "2026-12-24_cip0030-run-summary"
related_cips:
  - "0030"
---

# Task: Per-stage row records from bound compute arguments

## Description

Write `_runs/records/<stage>.parquet`, holding the latest record for each
pair of index and compute. Fields are those in the CIP-0030 table: `index`,
`run_id`, `function`, `version`, `fields`, `settings`, `prompt_hash`,
`finished` and `reply_source`.

`settings` holds the arguments as the function received them, after defaults:
bind the plan's arguments to the function's signature and record the bound
values. Long text is stored as a hash.

## Acceptance Criteria

- [x] A run with a stub model records the model, temperature, prompt variant and prompt hash for every row.
- [x] A config that leaves out `temperature` records the function's default value.
- [x] A cached reply is recorded with `reply_source: cache`.
- [x] Running a row again replaces its record; earlier records for other rows are kept.
- [x] Pressing a page button writes the same record as a run.
- [x] Records are written only after the stage saves; a run stopped before saving writes none.
- [x] Records contain no phrase text, source text or keys.

## Implementation Notes

Function `version` needs vongole's function versions to reach the compute
plan, a change shared with CIP-002E. Until `reply_source` and the model
version are available, record them as `unknown`.

## Related

- CIP: 0030 (Part 1)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.

### 2026-12-24

Completed. `referia/assess/row_records.py` builds records from the plan's
arguments bound to the registered function's signature, so a left-out
argument records the function's default. `Compute.apply` adds a record for
each successful write while a populate batch collects them. Runs write
`_runs/records/<stage>.parquet` after the stage saves. Page populate-all
batches write after their flush; a single page press writes on the next Save.
Rows a rerun skips keep the record of the run that made them. Tests are in
`tests/test_cip0030_row_records.py`.
