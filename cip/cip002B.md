---
author: "Neil Lawrence"
created: "2026-12-22"
id: "002B"
last_updated: "2026-12-23"
status: "Implemented"
compressed: false
related_requirements:
  - "0018"
  - "0001"
related_cips:
  - "001D"
  - "0015"
  - "0021"
tags:
- cip
- web
- populate
- compute
- llm
- performance
title: "Concurrent Populate-All: Serial Read, Pooled Server-Bound Call, Serial Write"
---

# CIP-002B: Concurrent Populate-All: Serial Read, Pooled Server-Bound Call, Serial Write

## Status

- [x] Proposed - Initial idea documented
- [x] Accepted - Approved, ready to start work (2026-12-23)
- [x] In Progress - Actively being implemented (2026-12-23)
- [x] Implemented - Work complete, awaiting verification (2026-12-23)
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented (add reason, use superseded_by if replaced)
- [ ] Deferred - Postponed (use blocked_by field to indicate blocker)

## Summary

`PopulateButton` "… all" (CIP-001D) processes `args.batch` rows per POST, but
runs the compute for those rows one after another. For any network- or
server-bound compute — LLM completions and classifications, embedding APIs,
HTTP document fetches (`fetch_source`), or external validation endpoints — the
wall time is almost entirely network latency. In `dods-pub-dialogue`
11,240 units × 2 passes ≈ 22,500 sequential `gpt-4o-mini` calls take 6–9 hours
at ~1.1 s per call.

This CIP splits each batch into three phases across all `PopulateButton`
computes (not specific to a single LLM helper):

1. **Read (serial).** For each candidate row, focus the index, decide whether
   the compute should run (refresh / missing / memo rules unchanged), and
   resolve the keyword arguments from `args`, `row_args`, `column_args`, etc.
2. **Call (pooled).** Call the underlying function with those resolved
   keyword arguments in a bounded thread pool, for entries lynguine marks
   `parallel_safe` (declared `external` or `read-io`). Threads receive values only —
   no reviewer, no `CustomDataFrame`, no store handle.
3. **Write (serial).** In index order, focus each row and write the results to
   the declared target fields with the existing write rules (mode, mutability,
   `on_error: empty`, memo digest). Then `save_flows` once, as today.

Concurrency is declared per button in YAML (`args.concurrency`), so the
configuration still carries the flow.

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
- The pooled phase sees resolved values, never the data object. Whether an
  entry may be pooled is decided by lynguine (`plan.parallel_safe`, CIP-0034
  *Pooling policy*): the entry must not need the compute context, must not use
  `function_args`, and must declare a vongole `effect` of `external` or
  `read-io`. Decision (2026-12-23): `pure`, `pure-seeded`, `state-passing` and
  undeclared entries always run serially; the reasons are tabulated in
  CIP-0034. Referia pools only plans that report `parallel_safe`, so LLM
  seeds (`llm_extract_phrases`, `llm_embed`), HTTP fetches (`fetch_source`)
  and other server-bound candidates share one path, and anything else keeps
  today's serial behaviour. Referia never decides safety itself.
- With deterministic settings (temperature 0, diskcache keyed on prompt,
  model and temperature) the stored results are identical to a serial run;
  writes happen in index order, so the store content does not depend on
  thread scheduling.

### Lynguine dependency (lynguine CIP-0034)

`lynguine.assess.compute.Compute.run` currently interleaves read, call and
write for one focused index, and the closure from `gca_` resolves kwargs from
`data` inside the call. Lynguine CIP-0034 splits single-entry execution while
keeping `run` behaviour identical:

- `Compute.plan(data, compute) -> ComputePlan | None` — the existing
  should-run / memo / kwargs-resolution logic for the focused index, plus
  `plan.parallel_safe` (derived from the function's vongole `effect`).
- `Compute.call(plan) -> ComputeOutcome` — invokes `plan.callable_fn(**plan.kwargs)`
  without `data`, including the `development`-profile candidate scope.
- `Compute.apply(data, plan, outcome) -> None` — the existing write block
  (multi-output unpack, mode, mutability, `on_error`, memo digest update).
- `Compute.run` becomes `plan → call → apply`.

Referia's `Compute` subclass inherits `plan`, `call`, and `apply` unchanged.

### Division of responsibility

| Repository | Owns |
|---|---|
| lynguine | The `plan` / `call` / `apply` seam and the pooling rule (`parallel_safe`). |
| vongole | The `effect` declaration on each function, carried on registry entries, and thread-safe client reuse in its LLM and embedding helpers. |
| referia | The pool, `args.concurrency`, batch size, `chdir`, progress and the single flush. |

### Provider neutrality

Nothing in the pooling design depends on the LLM provider. Lynguine pools any
entry declared `external` or `read-io`, whether it calls OpenAI, Anthropic, a
local model server or a web fetch, and referia's batch runner only reads
`parallel_safe`. Referia's `LLMManager` already supports OpenAI and Anthropic.
The one OpenAI-specific piece is vongole's `llm_*` helpers, which construct
`openai.OpenAI()` directly; making them provider-agnostic is tracked separately
in vongole (`2026-12-23_provider-agnostic-llm-helpers`) and is not a
prerequisite for this CIP.

### Referia and vongole changes

In `referia/web/routes.py::_run_populate_all_and_respond` and
`referia/assess/web_review.py`:

- Read `args.concurrency` (default `1` → today's serial path, unchanged).
- When `> 1`: collect up to `batch` candidate rows with the existing skip
  rules, then call `WebReviewer.run_populate_batch(indices, compute_spec,
  concurrency=concurrency)`:
  - Hold `os.chdir(self._directory)` across the entire batch (`plan → pool →
    apply`) rather than toggling it only inside `plan` and `apply`, so
    computes that resolve relative paths during `call` (such as `fetch_source`
    writing under `files/` in a subdirectory review) see the same working
    directory as `run_populate`.
  - When `compute_spec` is a list of multiple entries, execute entry-by-entry
    across the batch (`plan` all rows for entry *k* → pool `call` for
    `parallel_safe` plans, serial `call` otherwise → `apply` all rows in index
    order for entry *k*) so entry *k + 1* observes columns written by entry *k*.
  - Count per-row `n_ok` / `n_fail` as today (a row fails if any entry raises
    under `on_error: raise`, without aborting other rows in the batch), and
    flush once via `_flush_after_populate_batch`.

Client and cost-tracking thread safety:

- In `referia/util/llm.py`: guard `CostTracker.log_call` and budget checks
  with a `threading.Lock`, and guard `LLMManager.get_client` creation with a
  lock (`diskcache.Cache` is already thread- and process-safe).
- In `vongole/functions/llm.py`: reuse a cached process-level `OpenAI()`
  client (keyed on API configuration and guarded by a lock) instead of
  constructing a fresh `OpenAI()` / `httpx.Client` on every call, so pooled
  threads share keep-alive TLS connections and do not leak sockets across long
  runs.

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

0. **Prerequisites** (completed in referia #117 and lynguine #130):
   - `2026-12-23_populate-all-batch-flush-silent`: fixed mixed-dict parquet
     serialisation and surfaced failed batch flushes.
   - `2026-12-23_populate-all-rescans-filled-rows`: pre-selected unfilled rows
     in one vectorised pass. Live re-measurement on `dods-pub-dialogue`
     `02_extract` (2026-12-23): 10-unit batch dropped from ~63 s to ~12.5 s
     (10–12 s in sequential LLM calls, 0.12 s parquet save, 1.3–2.2 s
     inter-batch HTTP round-trip). Calls are now ~90% of batch time.
1. **Lynguine CIP-0034** (requires sign-off): `plan` / `call` / `apply` split
   with `run` unchanged; tests that `run` output is identical on the existing
   suite.
2. **Vongole**:
   - Emit `"effect": spec.effect` on registry entries (admitted and
     candidate), so lynguine can set `parallel_safe` (CIP-0034).
   - Reuse a thread-safe cached `OpenAI()` client in
     `vongole.functions.llm` so concurrent calls share keep-alive connections.
3. **Referia**:
   - `WebReviewer.run_populate_batch` (serial `plan`, pooled `call` for
     `parallel_safe` entries, serial `apply` in index order, review-directory
     `chdir` held across the batch).
   - Concurrent branch in `_run_populate_all_and_respond` behind
     `args.concurrency > 1`.
   - Locks in `LLMManager` / `CostTracker`.
4. **Study config** (`dods-pub-dialogue/02_extract.md`): set `batch` and
   `concurrency` on the extract buttons.

## Backward Compatibility

Default `concurrency: 1` keeps the current serial behaviour. No YAML changes
are required for existing reviews. Progress chip, chaining, pause and
`skip_filled` / `once` / `refresh_if` semantics are unchanged.

## Testing Strategy

- Lynguine (CIP-0034): `run` regression tests unchanged; unit tests for
  `plan` / `call` / `apply` covering refresh, missing, memo skip,
  `on_error: empty`, multi-output and append/prepend modes.
- Referia: a stub compute that sleeps and records thread identity; assert
  that results are written to the right rows in index order, that pooled
  threads never receive the data object, that `concurrency: 1` matches the
  current path, that multi-entry compute lists chain across entries, and that
  one failing row counts in `n_fail` without blocking the others.
- `context: true`, `function_args`, and non-`external` / non-`read-io`
  entries always run serially, even when `args.concurrency > 1`.
- Study check: run a 200-unit slice serially and with `concurrency: 8` at
  temperature 0 and compare `extracts.parquet` row for row.

## Related Requirements

- [REQ-0018](../requirements/req0018_rolling-populate-all.md): Rolling
  populate-all batches that remain responsive, watchable, and pausable on
  large corpora.
- [REQ-0001](../requirements/req0001_compute-testable-lynguine-layering.md):
  Testable compute layering between lynguine (`plan`/`call`/`apply`) and
  referia (`run_populate_batch`).

## Implementation Status

- [x] Prerequisite bugs closed (silent batch flush, filled-row rescan; live batch 63 s → 12.5 s)
- [x] Lynguine CIP-0034 (`plan` / `call` / `apply`) accepted
- [x] Lynguine CIP-0034 split implemented with regression tests (lynguine #133; closed in #135)
- [x] Vongole emits `effect` on registry entries (vongole #41)
- [x] Vongole `OpenAI` client reuse across threads (vongole #42)
- [x] Referia `run_populate_batch` and `args.concurrency` support
- [x] Thread-safe `LLMManager` / `CostTracker`
- [x] Study config updated and serial/concurrent equivalence checked

## References

- `referia/web/routes.py` — `_populate_batch_size`, `_run_populate_all_and_respond`
- `referia/assess/web_review.py` — `run_populate`, `save_flows`
- `referia/util/llm.py` — `LLMManager`, `CostTracker`
- `lynguine/assess/compute.py` — `gca_` (`compute_function`, `resolve_kwargs`), `Compute.run`
- `dods/tenets/dods/` — stores-are-read-or-written, configs-carry-the-flow
