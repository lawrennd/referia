---
id: "2026-12-23_cip002b-run-populate-batch"
title: "Concurrent populate-all: WebReviewer.run_populate_batch and args.concurrency"
status: "Ready"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-23_cip002b-thread-safe-llm-manager"
related_cips:
  - "002B"
---

# Task: Concurrent populate-all: WebReviewer.run_populate_batch and args.concurrency

## Description

Add `WebReviewer.run_populate_batch(indices, compute_spec, concurrency=...)` in
`referia/assess/web_review.py` using lynguine CIP-0034's `plan` / `call` /
`apply`: plan serially, call `parallel_safe` plans in a bounded
`ThreadPoolExecutor` (others serially), and apply serially in index order.
Branch to it from `referia/web/routes.py::_run_populate_all_and_respond` when
`args.concurrency > 1`; `concurrency: 1` (the default) keeps today's serial
path unchanged. Bump referia's lock to the lynguine and vongole `main`
commits that carry CIP-0034, entry `effect`, and the shared OpenAI client.

## Acceptance Criteria

- [ ] `os.chdir(self._directory)` is held across the whole batch (`plan → pool → apply`).
- [ ] Multi-entry compute lists run entry by entry across the batch, so entry *k + 1* sees columns written by entry *k*.
- [ ] Per-row `n_ok` / `n_fail`: one failing row does not abort the others; flush happens once via `_flush_after_populate_batch`.
- [ ] `context: true`, `function_args`, and entries not declared `external` / `read-io` run serially even when `concurrency > 1`.
- [ ] Pooled threads never receive the data object.
- [ ] Progress chip, chaining, pause and `skip_filled` / `once` / `refresh_if` behave as today.
- [ ] Tests with a stub compute that sleeps and records thread identity cover row placement, index order, serial equivalence at `concurrency: 1`, multi-entry chaining and partial failure.
- [ ] `uv.lock` points at lynguine and vongole commits that include CIP-0034 and vongole #41 / #42.

## Implementation Notes

Work in a worktree; the live `/Users/neil/lawrennd/referia` checkout serves
`referia serve` on port 8002.

## Related

- CIP: 002B
- Lynguine CIP-0034 (`plan` / `call` / `apply`, `parallel_safe`)

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002B was accepted.
