---
id: "2026-12-23_populate-all-batch-flush-silent"
title: "Populate-all batch flush can fail silently, leaving results only in memory"
status: "Proposed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
category: "bugs"
related_cips: ["001D", "0021"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- populate
- persistence
---

# Task: Populate-all batch flush can fail silently, leaving results only in memory

## Description

CIP-001D promises that each populate-all batch is on disk before the next
POST. `_flush_after_populate_batch` (`referia/web/routes.py`) calls
`save_flows` or `save_cache_flows`, but catches every exception and logs it at
`debug`. A failed write is therefore invisible: the progress chip advances, the
server log shows nothing, and the results live only in the server's memory
until a later save succeeds or the process exits.

On dods-pub-dialogue `02_extract` (2026-12-23, server on port 8002 started
07:22), lynguine logged `Saving data for flow type 'output'` after every
10-unit batch (more than 3,000 such lines in `lynguine.log`), yet
`_data/corpus/extracts.parquet` kept its 2026-12-18 22:21 mtime and 11,240 rows
with no `2026_AICAM_*` units. A search for `.parquet`/`.yml`/`.db`/`.json`
files modified in the previous five minutes under the project, the source
checkouts and the temp directories found nothing. lynguine logs the "Saving"
line *before* `access.io.write_data`, so the line does not show that the write
happened.

The root cause of the write failure on `02_extract` is not yet known. Candidates
to rule out:

- `write_data` raises (for example a parquet schema or dtype mismatch between
  the existing payload columns and the new rows, or a path-resolution error
  from the inherited `01_chunk` output interface), and the exception is
  swallowed.
- The `output` partition being saved is not the `extracts.parquet` interface,
  because of `inherit: along: output` from `01_chunk`, so the write goes
  elsewhere or is skipped.
- The new values are written to a partition (for example cache) that
  `_save_flow_types` does not persist for this page.

## Acceptance Criteria

- [ ] Root cause for `02_extract` identified and recorded here.
- [ ] A failed batch flush is logged at `warning` (or higher) with the exception
      and the target store path, through `_log_route_error` or equivalent.
- [ ] A failed flush is visible in the progress chip (for example "N populated,
      not saved"), and chaining stops rather than computing more unsaved rows.
- [ ] lynguine's `_save_flow_types` logs the resolved store path and logs a
      second line after `write_data` returns, so "saved" in the log means saved.
- [ ] Regression test: a populate-all batch whose flush raises returns a
      warning chip and does not chain.
- [ ] Regression test (lynguine or referia): a page that inherits along
      `output` with its own output store writes populated columns to its own
      store.

## Implementation Notes

- Diagnose first, without stopping the live server: run a one-off
  `save_flows()` against a reviewer built from `02_extract.md` on a copy of the
  data and let the exception surface. Do not kill port 8002 until the new rows
  are confirmed on disk or exported, or roughly an hour of LLM calls is lost.
- The flush helper is shared by every populate-all page; surfacing the error
  must not break pages whose target is a non-persisted column.
- lynguine logging change is a one-line addition in
  `lynguine/assess/data.py` `_save_flow_types`.

## Related

- CIP: 001D (populate-all), 0021 (rolling batches)
- Sibling task: `2026-12-23_populate-all-rescans-filled-rows`
- Observed on: dods-pub-dialogue `02_extract.md` (Extract all, new AICAM documents)

## Progress Updates

### 2026-12-23

Task created with Proposed status after `02_extract` populate-all ran for
about 15 minutes with per-batch "Saving" log lines but no change to
`extracts.parquet`.
