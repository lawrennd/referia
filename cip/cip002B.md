---
author: "Neil Lawrence"
created: "2026-12-22"
id: "002B"
last_updated: "2026-12-23"
status: "Proposed"
compressed: false
related_requirements: []
related_cips:
  - "001D"
  - "0015"
tags:
- cip
- web
- populate
- llm
- performance
title: "Concurrent Populate-All: Serial Read, Pooled Pure Call, Serial Write"
---

# CIP-002B: Concurrent Populate-All: Serial Read, Pooled Pure Call, Serial Write

## Status

- [x] Proposed - Initial idea documented
- [ ] Accepted - Approved, ready to start work
- [ ] In Progress - Actively being implemented
- [ ] Implemented - Work complete, awaiting verification
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented (add reason, use superseded_by if replaced)
- [ ] Deferred - Postponed (use blocked_by field to indicate blocker)

## Summary

`PopulateButton` "… all" (CIP-001D) processes `args.batch` rows per POST, but
runs the compute for those rows one after another. For LLM computes the wall
time is almost entirely network latency, so a full extraction pass is slow:
in `dods-pub-dialogue` 11,240 units × 2 passes ≈ 22,500 sequential
`gpt-4o-mini` calls, 6–9 hours at ~1 s per call.

This CIP splits each batch into three phases:

1. **Read (serial).** For each candidate row, focus the index, decide whether
   the compute should run (refresh / missing / memo rules unchanged), and
   resolve the keyword arguments from `args`, `row_args`, `column_args`, etc.
2. **Call (pooled).** Call the underlying pure function with those resolved
   keyword arguments in a bounded thread pool. Threads receive values only —
   no reviewer, no `CustomDataFrame`, no store handle.
3. **Write (serial).** In index order, focus each row and write the results to
   the declared target fields with the existing write rules (mode, mutability,
   `on_error: empty`, memo digest). Then `save_flows` once, as today.

Concurrency is declared in YAML (`args.concurrency`), so the configuration
still carries the flow.

## Motivation

The batch size of 10 (`_populate_batch_size`) is a per-request chunk, not a
concurrency level. Each batch costs `batch × call latency + one save_flows`.
In the pub-dialogue study `save_flows` on `extracts.parquet` (11,240 rows)
is ~0.2 s against ~10 s of sequential calls, so raising `batch` alone buys
almost nothing. The calls themselves are I/O-bound and independent across
rows, which is the case a thread pool handles well.

The per-batch flush is not always cheap. When this CIP was drafted, `02_embed`
wrote `embeds.parquet` (~620 MB, ~4.5 s to rewrite) plus a packed
`records.parquet` (one ~570 MB row, ~200 s to rewrite with pandas). The study
has since dropped the pack (lynguine CIP-0028 key morphisms), but the lesson
holds: if a large output is rewritten on every populate-all flush, an "Embed
all" run is dominated by saves (≈1,100 batches of 10), not API calls. Flush policy for
expensive outputs (for example pack only on explicit Save or at the end of a
populate-all run) is a separate question and should get its own CIP; here it
means `batch` should be tuned per stage.

Alternatives considered and rejected:

- **Merge concern and benefit into one call.** Halves the call count but
  changes the method (the write-up specifies separate passes).
- **Provider prompt caching.** OpenAI caches only prompts ≥ 1024 tokens; these
  extraction prompts are ~400–600 tokens.
- **OpenAI Batch API.** 50% cheaper but asynchronous (≤ 24 h). It needs a
  submit/collect design that does not fit an interactive button; out of scope.
- **A side script that calls the API and writes the parquet.** A bridge
  script outside the flow — violates the DODS tenets (stores are written only
  by `save_flows` from declared outputs).
- **Threads that each call `reviewer.run_populate`.** `set_index` /
  `set_value` mutate shared focus state; not thread-safe.

## Detailed Description

### Why this preserves the data-flow architecture

- Inputs still come only from declared fields via `row_args` / `column_args`.
- Outputs still go only to the compute's declared `field:` targets, through
  `set_value_column`, and are persisted only by `save_flows`.
- The pooled phase sees resolved values, never the data object. A function
  that needs the compute context (`context: true` in its registry entry) is
  not pure in this sense and always runs on the serial path.
- With deterministic settings (temperature 0, diskcache keyed on prompt,
  model and temperature) the stored results are identical to a serial run;
  writes happen in index order, so the store content does not depend on
  thread scheduling.

### Lynguine dependency

`lynguine.assess.compute.Compute.run` currently interleaves read, call and
write for one focused index, and the closure from `gca_` resolves kwargs from
`data` inside the call. The split needs a small lynguine refactor that keeps
`run` behaviour byte-identical:

- `Compute.plan(data, compute) -> Plan | None` — the existing should-run /
  memo / kwargs-resolution logic for the focused index (`resolve_kwargs` is
  already exposed on the closure for the memo path).
- `Compute.call(plan) -> Any` — `list_function["function"](**plan.kwargs)`,
  including the development-profile candidate scope; raises for
  `context: true` entries.
- `Compute.apply(data, plan, result_or_exc)` — the existing write block
  (multi-output unpack, mode, mutability, `on_error`, memo digest update).
- `Compute.run` becomes `plan → call → apply`.

This is a lynguine change and needs its own lynguine CIP, agreed before work
starts. Referia's `Compute` subclass inherits it unchanged.

### Referia change

In `referia/web/routes.py::_run_populate_all_and_respond`:

- Read `args.concurrency` (default `1` → today's serial path, unchanged).
- When `> 1`: collect up to `batch` candidate rows exactly as now (same skip
  rules), build plans serially, submit `call` to a
  `ThreadPoolExecutor(max_workers=concurrency)`, then apply results serially
  in index order, count `n_ok` / `n_fail` as now, and flush once.
- `WebReviewer` gains `plan_populate(index, compute_spec)` /
  `apply_populate(plan, result)` thin wrappers that handle the `chdir` to the
  review directory the way `run_populate` does.

`LLMManager` changes for safe concurrent use:

- Guard `CostTracker.log_call` and budget checks with a lock.
- `get_client` creation under a lock (clients are reused once created).
- `diskcache.Cache` is already thread- and process-safe.

### Configuration

```yaml
- type: PopulateButton
  field: _extract_concern
  args:
    description: Extract concerns
    all: true
    once: true
    batch: 50
    concurrency: 8
    compute: *concern_compute
```

A larger `batch` keeps the pool full; `concurrency` should be set to the
provider rate tier (each extraction call is ~600 input tokens; 16 concurrent
calls can exceed low-tier tokens-per-minute limits). Existing retry with
exponential backoff handles 429s.

## Implementation Plan

0. **Prerequisites** (backlog bugs, land first):
   - `2026-12-23_populate-all-batch-flush-silent`: per-batch flushes must be
     verifiably durable before more rows are computed per batch.
   - `2026-12-23_populate-all-rescans-filled-rows`: on an incremental run
     (2026-12-23, `02_extract`, 11,240 filled + ~930 new units) each 10-unit
     batch spent ~50 s rescanning filled rows and ~13 s on calls. Concurrency
     only addresses the 13 s, so the scan fix comes first and the benefit of
     this CIP should be re-measured afterwards.
1. **Lynguine CIP** (requires sign-off): `plan` / `call` / `apply` split with
   `run` unchanged; tests that `run` output is identical on the existing suite.
2. **Referia**:
   - `WebReviewer.plan_populate` / `apply_populate`.
   - Concurrent branch in `_run_populate_all_and_respond` behind
     `args.concurrency > 1`.
   - Locks in `LLMManager` / `CostTracker`.
3. **Study config** (`dods-pub-dialogue/02_extract.md`): set `batch` and
   `concurrency` on the extract buttons.

## Backward Compatibility

Default `concurrency: 1` keeps the current serial behaviour. No YAML changes
are required for existing reviews. Progress chip, chaining, pause and
`skip_filled` / `once` / `refresh_if` semantics are unchanged.

## Testing Strategy

- Lynguine: `run` regression tests unchanged; unit tests for `plan` /
  `call` / `apply` covering refresh, missing, memo skip, `on_error: empty`,
  multi-output and append/prepend modes.
- Referia: a stub compute that sleeps and records thread identity; assert
  that results are written to the right rows in index order, that pooled
  threads never receive the data object, that `concurrency: 1` matches the
  current path, and that one failing row counts in `n_fail` without blocking
  the others.
- `context: true` functions always run serially.
- Study check: run a 200-unit slice serially and with `concurrency: 8` at
  temperature 0 and compare `extracts.parquet` row for row.

## Related Requirements

None filed yet; this is a performance change to CIP-001D populate-all.

## Implementation Status

- [ ] Prerequisite bugs closed (silent batch flush, filled-row rescan)
- [ ] Lynguine CIP for `plan` / `call` / `apply` agreed
- [ ] Lynguine split implemented with regression tests
- [ ] Referia `plan_populate` / `apply_populate`
- [ ] Concurrent populate-all branch behind `args.concurrency`
- [ ] Thread-safe `LLMManager` cost tracking
- [ ] Study config updated and serial/concurrent equivalence checked

## References

- `referia/web/routes.py` — `_populate_batch_size`, `_run_populate_all_and_respond`
- `referia/assess/web_review.py` — `run_populate`, `save_flows`
- `referia/util/llm.py` — `LLMManager`, `CostTracker`
- `lynguine/assess/compute.py` — `gca_` (`compute_function`, `resolve_kwargs`), `Compute.run`
- `dods/tenets/dods/` — stores-are-read-or-written, configs-carry-the-flow
