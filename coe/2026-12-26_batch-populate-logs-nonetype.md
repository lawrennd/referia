---
id: "2026-12-26_batch-populate-logs-nonetype"
title: "Batch populate failures log NoneType: None and hide the stored exception"
class: 1
owner: "Neil D. Lawrence"
status: "Closed"
created: "2026-12-26"
last_updated: "2026-12-27"
incident_date: "2026-12-26"
spawned_cips: ["0034"]
spawned_backlog:
  - "2026-12-25_run-row-errors-masked"
spawned_requirements: []
tags:
  - coe
  - run
  - populate
  - logging
  - diagnostics
---

# CoE: Batch populate failures log NoneType: None

> **Correction of Error** (CIP-0016). CoEs are orthogonal to the WHY→WHAT→HOW→DO
> hierarchy. They examine where the hierarchy broke and produce items at the appropriate
> level to fix it. The CoE itself does not implement fixes — it produces outputs (CIPs,
> backlog tasks, requirements, tripwires) that are implemented separately.
>
> Blameless: focus on process, tooling, and design — not people.

## Summary

On 2026-12-25 a CIP-0003 extract failed on every row, and `lynguine.log`
recorded `Populate failed … NoneType: None`. The same logging path ran
again on 2026-12-26 when `prompt_c` failed every extract row. The runner
stores each batch exception, then calls `log.exception` outside `except`,
so the traceback is empty. CLI `--verbose` can still print grouped causes;
the default log, `run.yml`, and the final summary cannot. Recurrence
prevention: log the stored exception, persist grouped causes, and lead a
total row failure ahead of a consequential check (CIP-0034).

## Severity

**Class**: 1

**Blast radius**: Every `referia run` that uses populate concurrency
greater than 1 and hits a row error. Serial populate already logs inside
`except`. Maintainers lose the cause in `lynguine.log` and in the run
record, which lengthens diagnosis of unrelated populate failures.

## Impact

The 2026-12-25 trial needed a one-row reviewer call to recover a
`ValueError`. The 2026-12-26 `prompt_c` diagnosis needed saved CLI
stdout, because the log and run record still showed no cause. The
underlying populate bugs were real; this CoE is about the missing
diagnostic, which delayed both investigations.

## Timeline

- CIP-002B — concurrent populate stores per-row exceptions in
  `run_populate_batch`
- CIP-002D — `referia run` logs populate failures through the shared runner
- 2026-12-25 — CIP-0003 trial: every extract row fails; log shows
  `NoneType: None`; backlog `2026-12-25_run-row-errors-masked` opened
- CIP-0030 — `--verbose` `batch_finished` events gain `failure_causes`
- 2026-12-26 00:01–00:47Z — `prompt_c` extract fails every row; log again
  shows `NoneType: None`
- 2026-12-26 morning — saved CLI stdout supplies
  `OperationalError: unable to open database file`

## Evidence / metrics

- `referia/assess/runner.py` batch branch: `log.exception` after the
  `try`/`except` that collected `batch_failures`
- Serial branch: `log.exception` inside `except Exception as exc`
- Overnight `lynguine.log`: `NoneType: None` on every `prompt_c` row
- Overnight CLI `--verbose`: `OperationalError: unable to open database file`
- `prompt_c` `run.yml`: row counts only; no exception text

## What happened

The batch runner logged populate failures without the stored exception,
so the overnight log hid the cache error.

## Incident questions

### Detection

1. **When did you learn there was impact?**
   - 2026-12-25, when the trial extract failed and the log showed
     `NoneType: None`. Confirmed again on 2026-12-26 for `prompt_c`.
2. **How did you learn there was impact?**
   - Human review of `lynguine.log` after a failed run.
3. **How can we reduce the time-to-detect in half?**
   - A regression test that fails when the batch log contains
     `NoneType: None`.

### Diagnosis

4. **What was the underlying cause of the impact?**
   - `log.exception` outside `except` after the batch collector had
     already stored the real exception.
5. **Was an internal activity underway during the incident?**
   - Yes. CIP-0003 extract runs with concurrency 8.
6. **How can we reduce the time-to-diagnose in half?**
   - Persist `failure_causes` on `run.yml` so a finished run still names
     the exception without `--verbose` stdout.

### Mitigation

7. **When did impact return to pre-incident levels (or when will it)?**
   - When CIP-0034 lands and a failing batch writes the exception type
     and message to the log and the run record.
8. **How does the owner know the system/process is properly restored?**
   - Regression tests green; a forced batch failure logs the exception
     text; `run.yml` stores the grouped cause.
9. **How did you determine where and how to mitigate?**
   - Compared the serial `except` path with the batch path; confirmed
     `sys.exc_info()` is empty at the `log.exception` call.
10. **How can we reduce the time-to-mitigate in half?**
    - Treat any `log.exception` outside `except` as a defect in review.

## 5 Whys

1. **Why** did `lynguine.log` fail to name the `prompt_c` exception?
   - Because each failure line ended with `NoneType: None`.
2. **Why** was the traceback empty?
   - Because the runner called `log.exception` with no active exception.
3. **Why** was there no active exception?
   - Because `run_populate_batch` catches per-row errors and returns them
     in a dict; the runner logs later, outside `except`.
4. **Why** did the runner use `log.exception` there?
   - Because the serial path used `log.exception` inside `except`, and
     the batch path copied the call without the `except`.
5. **Why** did that survive the 2026-12-25 report?
   - Because `--verbose` later printed causes on stdout, which made the
     CLI look sufficient, while the log, `run.yml`, and default summary
     still omitted the cause. The backlog stayed Proposed.

## Traceability artifacts missing or incorrect

- Backlog `2026-12-25_run-row-errors-masked` existed with no CIP
- No regression test asserted that batch logs contain the exception
- CIP-0030 added verbose causes and left the log path unchanged

## Follow-up outputs

### Backlog tasks

- [x] Surface stored batch exceptions — owner: Neil D. Lawrence —
      `backlog/bugs/2026-12-25_run-row-errors-masked.md`
      Complete, including the dry-run registry warning (2026-12-27).

### CIPs

- [x] CIP-0034: Surface stored populate-batch exceptions in logs and run records

### Requirements

- None

### Validation tripwires

- [x] Unit test: batch failure log contains the exception type and message
- [x] Unit test: run record stores the grouped cause

## Checklist

- [x] Severity class assigned
- [x] Single-threaded owner named
- [x] Summary written (stand-alone)
- [x] Impact documented
- [x] Timeline documented
- [x] Incident questions answered
- [x] 5 Whys completed
- [x] Missing/incorrect traceability artifacts identified
- [x] Follow-up outputs listed with owners (and created)
- [x] CoE status updated to Analysed once outputs are created
- [x] CoE status updated to Closed once outputs are implemented
      Closed 2026-12-27. In an offline two-folder run with the cache fix undone,
      every row of the second folder failed and the run result named the
      `OperationalError`, its count and its first row.
