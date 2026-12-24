---
id: "2026-12-24_cip0030-run-summary"
title: "Write a run summary (_runs/<run_id>/run.yml) for every run"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0030"
---

# Task: Write a run summary for every run

## Description

Give each run a `run_id` and write `_runs/<run_id>/run.yml` from the shared
runner. The summary records the fields listed in CIP-0030 Part 1: times,
final state, source (`command`, `RunButton` or `page`), study commit and
whether it had uncommitted changes, referia, lynguine and vongole versions,
variant name, stages run and options, each stage's parameters as used, and
rows run, skipped and failed for each button.

## Acceptance Criteria

- [x] `referia run` and `RunButton` write `run.yml` with all the listed fields.
- [x] Each page press, including populate-all, gets its own `run_id` and a `run.yml` with source `page`.
- [x] A run that fails or is stopped still writes `run.yml` with its final state.
- [x] Package commits are recorded when installed from source, and omitted otherwise.
- [x] `run.yml` contains no source text, phrases or API keys.

## Implementation Notes

The runner is `run_populate_step_batch` in `referia/assess/runner.py`.
Whether `_runs/` is committed is CIP-0030 open question 1; this task only
writes the files.

## Related

- CIP: 0030 (Part 1, "What is recorded")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.

Completed. `referia/assess/run_record.py` writes the summary. `execute_run`
records each stage, its parameters, button counts and saves, and ends as
`completed`, `partial`, `failed` or `stopped` (Ctrl-C or SIGTERM from
`referia run`). Page presses get `source: page`; one populate-all chain,
across batches, shares one `run_id`, and Pause ends it as `stopped`, so
Resume starts a new run. Row counts in a chain are running totals. Tests are
in `tests/test_cip0030_run_summary.py`.
