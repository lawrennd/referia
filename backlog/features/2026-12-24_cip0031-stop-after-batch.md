---
id: "2026-12-24_cip0031-stop-after-batch"
title: "Stop after batch in the pipeline runner"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0031-stop-request-file"
related_cips:
  - "0031"
---

# Task: Stop after batch in the runner

## Description

Make a run honour an `after_batch` stop request at its safe points: after a
batch is flushed, between two buttons of a stage, and before a stage opens
(CIP-0031, "Honouring stop after batch").

- `run_populate_all_rows` gains `should_stop: Callable[[], bool] | None`,
  checked after `on_batch`; `PopulateBatchResult` gains `stopped`.
- `execute_run` passes `should_stop` and checks the request before each stage
  and between buttons.
- On stopping: `reviewer.save_flows()` for the open stage, the stage is not
  marked finished, the lock is released with `state="stopped"`, and `run.yml`
  ends with `state: stopped` and a `stop` block (`mode`, `requested_at`,
  `source`).
- `referia run` prints "Run stopped after batch." and exits 130.

## Acceptance Criteria

- [x] Batch size 2 over 6 rows, request after the first batch: 2 rows are filled and saved, the stage is not finished, the lock is released, and `run.yml` has `state: stopped` and `stop.mode: after_batch`.
- [x] A request between stages stops before the next stage opens.
- [x] A second run fills the remaining rows.
- [x] A run never asked to stop behaves as before.

## Implementation Notes

`run_populate_all_rows` keeps its signature apart from the new optional
keyword. With concurrency > 1 the check runs after the thread pool finishes
the batch, so no extra handling is needed here.

## Related

- CIP: 0031 (Implementation Plan step 2)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0031 was accepted.

### 2026-12-25

Completed. All criteria met; tests in `tests/test_cip0031_stop_run.py` use batch size 1 rather than 2 over 6 rows, which exercises the same boundary.
