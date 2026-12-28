---
id: "2026-12-28_lynguine-cip0040-overrides"
title: "Fit referia's overrides to lynguine's cell access by index"
status: "Completed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "features"
related_cips: ["0035"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- lynguine
- focus
---

# Task: Fit referia's overrides to lynguine's cell access by index

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

This is step 2 of lynguine CIP-0040. lynguine now has `get_cell` and `set_cell`, which
do not move the focus. Its `set_value` and `set_cell` both write through `_write_cell`.

referia's write rules are in its own `set_value`, so lynguine's `set_cell` would skip
them. referia also has its own `set_cell`, which moves the focus and restores it. Its
`Compute.plan` and `Compute.run` do not accept an index.

## Acceptance Criteria

- [x] The write rules are in `_write_cell`, and apply to `set_value` and `set_cell`
- [x] referia's own `set_cell` is removed
- [x] `set_cell` runs no pre-computes or post-computes and leaves the focus alone
- [x] `get_value` and `set_value` behave as before
- [x] `Compute.plan` and `Compute.run` pass on an index, selector and subindex if given
- [x] `uv.lock` uses a lynguine that has `set_cell`
- [x] `_default_subindex` gives the first entry, as `set_index` does
- [x] The exception in `test_method_signature_validation` is removed after lynguine's step 4

## Implementation Notes

lynguine's `Compute.plan` and `Compute.run` accept an index from step 4 of its CIP-0040.
referia's had to accept one first.

lynguine's `apply` and `run_all` no longer call `set_index`, so they run no pre-computes
or post-computes. In `run_populate_batch`, a post-compute no longer runs after a pooled
result is written. `2026-12-26_cip0035-compute-by-index` decides when they should run.

`get_value` stays. It returns `None` when no column is chosen, before it looks for a
record. Looking for one fails when none is chosen
(`2026-12-28_get-index-recurses-without-a-record`). `set_value` stays as a short method
for the same reason, so that a parameter can be written with no record chosen.

Writing a parameter now clears the mapping cache. `set_value` did not, so a view could
show the old value.

## Related

- CIP: 0035
- lynguine CIP-0040

## Progress Updates

### 2026-12-28

Task created. The cell methods, `plan` and `run` are done.

Added `_default_subindex` after step 3 of lynguine CIP-0040, where views accept an index.
Only the exception in the signature test is left, until step 4.

`uv.lock` uses the lynguine with step 4 (lynguine PR 194). The exception is removed, and
the tests that stood in for the old calls are updated. This is complete.
