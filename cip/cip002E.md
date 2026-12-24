---
author: "Neil Lawrence"
created: "2026-12-23"
id: "002E"
last_updated: "2026-12-24"
status: "Proposed"
compressed: false
related_requirements: ["0010", "0011"]
related_cips: ["002B", "002D", "002F", "0030"]
tags:
- cip
- pipeline
- compute
- caching
- reproducibility
title: "Skip unchanged computes across runs"
---

# CIP-002E: Skip unchanged computes across runs

**Repository:** `lawrennd/referia`. The hashing change belongs in lynguine and the version field in vongole, so each will need its own sign-off, as CIP-002B did with lynguine CIP-0034.
**Order:** 3 of 5. Depends on CIP-002D. In `dods-pub-dialogue`, also depends on that study's CIP-0002. Acceptance waits for CIP-0030: review this CIP again once its run records are in place.

## Status

- [x] Proposed - Initial idea documented
- [ ] Accepted - Approved, ready to start work
- [ ] In Progress - Actively being implemented
- [ ] Implemented - Work complete, awaiting verification
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented
- [ ] Deferred - Postponed

## Summary

Record, for each compute a run performs, a hash of what went in. On the next run, skip the compute if nothing that went in has changed. The record is kept on disk, so it works across sessions.

## Motivation

`skip_filled` asks whether a value is present, not whether it is current. After a parameter change, that leaves a choice between keeping old results and recomputing everything. Extraction alone is about 22,500 LLM calls per prompt arm (CIP-002B).

The `inherit` chain cannot decide this. It is linear, so a change to σ² in `04_grain` would mark `05_shared`, `06_distance` and `08_temporal` as out of date. None of them uses σ².

Lynguine has an input hash (`memo: inputs`, CIP-001F), but it is not ready to be saved:

- It lasts for one session.
- It identifies a function by name only, so a code change is not noticed.
- It can give one hash to different data. Two 1,000-row pandas Series differing in one row matched, as did two object arrays of 3,072-value vectors differing in one value. Both are shortened to a printed summary before hashing.
- `refresh: true` bypasses it, and the study's compute buttons set that.

Regular numeric arrays, which is how embeddings reached `kmeans_by_kind` in testing, are hashed in full.

## Detailed Description

### What is hashed

The key for one compute on one row combines:

1. the function name
2. the implementation version
3. every resolved argument, from `args`, `row_args`, `column_args` and constants
4. the output field names

`Compute.plan` already resolves the arguments, so dependencies come from what each compute actually receives. No separate dependency graph is needed. If an upstream compute reruns and produces the same values, everything downstream is still skipped.

### Computes this cannot handle

**A compute that reads its own output.** Its input changes as soon as it runs, so it would always run again. `02_embed` in `dods-pub-dialogue` does this today: in a test, its input hash changed after embedding with nothing else altered. That study's CIP-0002 fixes it. `referia check` should report any compute whose input field is also its output field, and a run should refuse to skip it.

**Arguments that are only a speed aid.** The embed compute also receives every unit's phrases through `prefetch_*` arguments, so that requests can be grouped. If these were hashed, changing one unit would rerun all of them. Leave `prefetch_*` out of the hash; the function's results do not depend on them.

### Hashing in lynguine

- Hash array bytes with their type and shape. Converting embeddings to JSON text would be slow: about 27,000 phrases × 3,072 values is roughly 670 MB as 64-bit numbers.
- Hash Series and nested or object arrays element by element.
- Give equal values equal hashes whether they arrive as a list, tuple or array, since types change on a save and reload.
- Raise an error for an unsupported type. Never fall back to its printed form.

### Implementation version

- **External computes (LLM, embedding, fetch)** use the declared `Spec.version`. If the source has changed but the version has not, the run warns and still skips, so that a cosmetic edit does not trigger a paid rerun.
- **Pure computes** also include a hash of the study's candidate source, covering `_compute/` and `analysis/`. This reruns more than strictly necessary, but those computes cost nothing.

Vongole registry entries need to carry the version through to the compute plan.

### The record

This CIP uses the per-stage record defined in CIP-0030 (`_runs/records/<stage>.parquet`), which holds the latest record for each row and compute. There is one record, not two. CIP-0030 supplies `index`, `function`, `version`, `fields`, `run_id`, `settings` and `finished`. This CIP adds two fields:

| Field | Meaning |
|---|---|
| `input_hash` | The key above |
| `output_hash` | The saved result, read back from disk |

If this CIP is built before CIP-0030, it writes the same file with only the fields it needs, and CIP-0030 adds the rest.

It is written only after the stage has saved. A crash can therefore cause extra work, but cannot mark unsaved work as done.

### Decision for each compute

| Input hash | Stored output | Action |
|---|---|---|
| Same | Same as recorded | Skip |
| Changed or absent | Same as recorded, or empty | Run |
| Any | Edited since the run | Keep the edit and report it |

The last row protects reviewer corrections. `--refresh` overrides it.

For `referia run`, this decision replaces `refresh: true`. Pressing a button on a page still always runs.

### Random computes

The free lens runs use temperature 0.7, and no response cache was found on that path. The record handles this correctly: with the same inputs, the stored runs are reused. The stored lens runs are the data, and deleting them means different ones next time.

### First use

Existing stores have no record. `referia run --adopt` records the current values as up to date without running anything. It should be used only when the stores are known to match the current parameters.

## Alternatives considered

- **Compare file modification times.** Simple, but every save touches a file, and checking out a repository resets them.
- **Hash whole stores and parameter files.** Any edit to `04_grain`'s output would rerun everything after it.
- **Use Snakemake or DVC.** Mature, but both need the flow restated outside the referia configs, and both work on files rather than fields.
- **Cache LLM replies only.** Useful, but it does not cover clustering or permutation tests, and it would make the five free lens runs identical because they share a prompt.

## Implementation Plan

1. Fix hashing in lynguine, with tests for the two collisions above.
2. Carry the implementation version from vongole to the compute plan.
3. Write and read the per-stage record.
4. Apply the decision table in the runner, and show reasons in `--dry-run`.
5. Add `--adopt`.

## Backward Compatibility

Interactive use is unchanged. Session hashes change value, which has no lasting effect because they are not stored today.

## Testing Strategy

- Changing any single element of an input changes the hash.
- A second run with no changes performs no computes.
- Changing `sigma2_rules` reruns PPCA, and the fingerprint if its weights change. It does not rerun shared structure, distance or temporal.
- Changing `crosscut_tech_fraction` reruns only shared structure.
- Changing one unit's phrases re-embeds that unit only.
- A compute that reads its own output is reported and never skipped.
- A reviewer edit is kept and reported.
- Stopping a run part-way and restarting gives the same stores as an uninterrupted run.
- Hashes match before and after a YAML and a parquet round trip.

## Open questions

- Should a changed source with an unchanged version block an external compute rather than warn? Proposed: warn.
- Should the record be committed with the study? Proposed: no, because the stores it describes are not committed.

## Related Requirements

- REQ-0010: compute is stateless and stores hold the results
- REQ-0011: store status is visible to the reviewer

REQ-0010 rules out hidden "already run, skip" state. The record must therefore appear in store status, and deleting it must never lose results.

## Implementation Status

- [ ] lynguine: complete hashing
- [ ] vongole: version on registry entries
- [ ] Per-stage record
- [ ] Runner decisions and dry-run reasons
- [ ] `--adopt`

## References

- lynguine `lynguine/assess/compute.py` (`plan`, `_jsonable_for_memo`, `_input_memo_digest`)
- vongole `vongole/registry.py` (`Spec.version`)
- lynguine CIP-001F, CIP-0034
