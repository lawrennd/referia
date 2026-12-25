---
id: "2026-12-24_cip0031-stop-request-file"
title: "Stop request file and helpers in runner.py"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0031"
---

# Task: Stop request file and helpers

## Description

Add `.referia-run/stop.json`, written next to `lock.json`, as the way to ask a
run to stop (CIP-0031, "Asking for a stop"). It names the `run_id`, the `mode`
(`after_batch` or `now`), `requested_at` and `source` (`run_button` or `cli`).

New functions in `referia/assess/runner.py`:

- `request_run_stop(root, *, run_id=None, mode="after_batch", source="cli") -> dict`
- `read_stop_request(root, run_id) -> dict | None`
- `clear_stop_request(root)`

## Acceptance Criteria

- [x] `request_run_stop` with no `run_id` uses the active lock's; it raises when no run is active or the `run_id` does not match.
- [x] `read_stop_request` returns `None` for a request naming another `run_id`.
- [x] The run clears `stop.json` when it takes the lock and when it releases it.
- [x] `status.json` carries `stop_requested: {mode, requested_at}` while a request is pending.
- [x] Unit tests cover request, read, clear, a mismatched `run_id` and no active run.

## Implementation Notes

The lock and status files already live in `.referia-run/` (CIP-002D). Write
`stop.json` atomically, as the lock is written, so a reader never sees half a
file.

## Related

- CIP: 0031 (Implementation Plan step 1)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0031 was accepted.

### 2026-12-25

Completed. All criteria met; tests in `tests/test_cip0031_stop_run.py`. `stop.json` is written atomically like the lock.
