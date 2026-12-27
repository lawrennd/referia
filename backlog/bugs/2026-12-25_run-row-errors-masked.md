---
id: "2026-12-25_run-row-errors-masked"
title: "referia run hides why rows failed: batch errors are logged without a traceback and never reach the run summary"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0034", "0030", "0031", "002D"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- run
- populate
- diagnostics
---

# Task: `referia run` hides why rows failed

## Description

When every row of a populate button fails, `referia run` reports the row ids
and nothing else. The cause of the failure is lost in three places.

### 1. Batch failures are logged with no exception

`run_populate_all_rows` / `populate_batch` (`referia/assess/runner.py`, the
`to_run` branch, around lines 836–851) collects the per-row exceptions that
`WebReviewer.run_populate_batch` returns as `batch_failures`. It then calls
`log.exception("Populate failed on field=%r index=%r", field, idx)` **outside
any `except` block**. `log.exception` reads `sys.exc_info()`, which is empty
there, so the log line ends with `NoneType: None`. The serial branch (around
line 820) is inside `except Exception as exc` and is fine.

### 2. The exception is kept but never reported

`failures_out[idx] = exc` holds the exception, and `PopulateBatchResult.failures`
carries it up. `pipeline_run.py` (line 679) then reduces it to
`[str(i) for i in out.failures]`, keeping only the row ids. `_print_run_result`
(`referia/cli.py`, line 759) prints `failed in <stage>/<field>: <ids>`. The
exception text is not in the terminal output, the run record (`run.yml`), or
`status.json`.

### 3. A failed check replaces the row-failure message

When a stage's checks fail, `result.error` is set to
`check '<name>' failed in <stage>` and the loop breaks before the
`"N row(s) failed in <stage>"` branch (`pipeline_run.py`, lines 701–710). If
every row failed, the checks that fail as a consequence ("chunks with
concerns: 0 is outside …") become the headline, and the user is steered
towards `--accept` instead of the cause.

### How it was found

dods-pub-dialogue, CIP-0003 five-document trial (2026-12-25). The primary run
from `02_extract` failed on all 681 rows within seconds, four times, with
`lynguine.log` showing only `Populate failed … NoneType: None`. The real error
was

```
ValueError: Function 'llm_extract_variant' is not registered on the selected
compute engine. Use compute_profile 'restricted' or 'unrestricted' ...
```

because `--compute-profile development` was passed without
`--candidate-path _compute`. It was found only by opening the stage reviewer by
hand and calling `run_populate` for one row. An earlier attempt had a separate
cause (an old vongole without `check_extract_kwargs`, raising `AttributeError`)
with the same invisible symptom.

## Acceptance Criteria

- [x] The batch branch logs each failure with its traceback, for example
      `log.error(..., exc_info=exc)`, so `lynguine.log` shows the exception.
- [x] `PipelineRun` records, for each failed button, the distinct exception
      messages with a count and one example row id (not one line per row), in
      `run.yml` and in the `referia run` output. Example:
      `681 rows failed: ValueError: Function 'llm_extract_variant' is not registered ... (first: <id>)`.
- [x] When a populate button has zero successes and at least one failure, the
      run's `error` leads with the row failure (and its cause), and stage
      checks are reported after it. The checks still run and are still
      recorded.
- [x] The `--dry-run` plan warns when a button's compute function is not
      registered under the selected profile, before any external call.
- [x] Regression tests: a batch where every row raises (a) logs the exception
      type and message, (b) puts the message in the run summary, (c) reports
      the row failure ahead of a consequential check failure.
- [x] The failure text carries no row content or API keys beyond the exception
      message (exceptions from providers can echo request text; truncate to a
      sensible length).

## Implementation Notes

- Item 1 is a one-line change: pass `exc_info=exc` (or loop with
  `logging.getLogger(...).error(..., exc_info=exc)`).
- `PopulateBatchResult.failures` already maps index to exception, so item 2
  needs a small grouping helper (`Counter` of `f"{type(e).__name__}: {e}"`) and
  a field on `StageResult` (today `failures: dict[str, list[str]]`). Keep the
  row-id list for existing consumers and add the grouped causes next to it.
- For item 3, change only the order of the error message, not whether checks
  run, so CIP-0030's recording of check results is unchanged.
- Item 4 can reuse the `gcf_` lookup that `plan_populate_button` already
  performs for effects; a registry miss there currently surfaces only at run
  time.

## Related

- CIP: 0030 (run records and stage checks), 0031 (run stop and accept), 002D
  (run CLI)
- Sibling: `2026-12-23_populate-all-batch-flush-silent` (same class of fault:
  an exception swallowed on the populate path)
- Observed on: dods-pub-dialogue-trial, `02_extract`, 2026-12-25

## Progress Updates

### 2026-12-25

Task created with Proposed status from the CIP-0003 trial. No fix yet.

### 2026-12-26

The same `NoneType: None` log hid the overnight `prompt_c` cache error.
CLI `--verbose` already prints grouped causes (`failure_causes`). CIP-0034
covers the log, the run record, the summary, and the headline error.
The `--dry-run` registry warning stays on this task and is out of
CIP-0034. CoE: `2026-12-26_batch-populate-logs-nonetype`.

CIP-0034 tests failed on the current code (`NoneType: None`, missing
`run.yml` causes, check headline first, summary without causes), then
passed after the log, record, summary, and headline fixes. The dry-run
registry warning remains open, so this task stays In Progress.

### 2026-12-27

The run plan now names each button whose compute function, or a function in its
`function_args`, is not registered under the selected profile. The warning is in
the `--dry-run` text and JSON (`unregistered_functions`), in the plan printed
before a run, and in the web `RunButton` plan. A stage that cannot open yet is
judged from its raw config, using the registry of a stage that did open; if no
stage opens, there is no warning. Exit codes are unchanged. The lookup had never
worked: see `2026-12-27_effect-registry-never-read`. All criteria are met.
