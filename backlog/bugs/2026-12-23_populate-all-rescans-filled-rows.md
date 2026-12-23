---
id: "2026-12-23_populate-all-rescans-filled-rows"
title: "Populate-all rescans every filled row on each batch"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
category: "bugs"
related_cips: ["001D", "0021", "002B"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- populate
- performance
---

# Task: Populate-all rescans every filled row on each batch

## Description

Each populate-all POST in `_run_populate_all_and_respond`
(`referia/web/routes.py`) walks `working` from the first row. For every row it
calls `reviewer.set_index(idx)` and `reviewer.get_value(target)`, then skips the
row if `_value_is_filled`. Only after that does it compute up to `args.batch`
unfilled rows. On a large page where most rows are already filled, the scan
dominates. The total cost of a run is roughly (filled rows) × (number of
batches), quadratic in the size of the page for an incremental fill.

Measured on dods-pub-dialogue `02_extract` (2026-12-23): 11,240 filled units
followed by about 930 new units at the end of the index. Each 10-unit batch
took 60–70 s, of which about 13 s was OpenAI calls (two per unit at about
1.4 s each) and about 50 s was the scan before the first call. Throughput was
about 6 s per unit against about 1.3 s of actual work.

CIP-002B (concurrent pure calls) would not help here: it parallelises the
13 s, not the 50 s.

## Acceptance Criteria

- [x] When `skip_filled` is on, the unfilled working indices are selected in
      one vectorised pass over the target column (`_unfilled_working`, via
      `_column_series` with `_value_is_filled` semantics).
- [x] `skip_empty` is applied per row to the pre-selected set only. That set
      is the unfilled rows, so the per-row cost is bounded by the rows that
      still need work; it is not vectorised.
- [x] When the target column is not visible on a partition (or the index has
      duplicates), the loop falls back to walking every row as before. The
      existing mock-reviewer tests exercise this path.
- [x] Progress counts: `n_skipped`/`n_classified` now count every filled row
      in the working set, not just those before the batch's break point, so
      `n_done` is the true filled-plus-populated total from the first batch.
      Final counts are unchanged.
- [x] Overwrite mode (`skip_filled: false`) is untouched and keeps
      `overwrite_seen`.
- [x] Benchmark (real `02_extract` store, 12,172 units, 11,240 filled):
      per-row scan 67.8 s, vectorised 0.01 s, identical 932-row unfilled set.
- [x] Test: `test_skip_filled_preselects_from_column_without_visiting_filled`
      (filled rows are never `set_index`ed; counts `5/6`).

## Implementation Notes

- `_count_filled_target` already reads the target column through
  `_column_series(...).reindex(working)` for the badge. The same read can
  produce the unfilled list, so the badge and the run agree on what "filled"
  means.
- `_value_is_filled` may need a Series form, or a per-value call over the
  already-extracted list. Either is far cheaper than `set_index` per row.
- Keep `set_index` per row only for the rows that are actually computed.
- Resuming from a remembered cursor is an alternative, but it breaks when rows
  are filled out of order (for example from the single-row button). Vectorised
  pre-selection does not have that problem.

## Related

- CIP: 001D (populate-all), 0021 (rolling batches), 002B (concurrent calls,
  should land after this)
- Sibling task: `2026-12-23_populate-all-batch-flush-silent`
- Observed on: dods-pub-dialogue `02_extract.md` (Extract all, new AICAM documents)

## Progress Updates

### 2026-12-23

Task created with Proposed status after timing `02_extract` populate-all from
`lynguine.log`.

Implemented on branch `populate-all-flush-and-rescan`; moved to In Progress
pending merge and a re-timed live run.

Merged in referia #117; re-timed live on `02_extract` (port 8002): 10-unit
batch dropped from ~63 s to ~12.5 s (10–12 s OpenAI calls + 0.12 s parquet
save + 1.3–2.2 s inter-batch round-trip). Marked Completed.
