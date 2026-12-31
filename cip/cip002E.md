---
author: "Neil Lawrence"
created: "2026-12-23"
id: "002E"
last_updated: "2026-12-31"
status: "Proposed"
compressed: false
related_requirements: ["0010", "0011", "001E", "0021"]
related_cips: ["002B", "002D", "002F", "0030", "0045"]
tags:
- cip
- pipeline
- compute
- caching
- reproducibility
title: "Skip unchanged computes across runs"
---

# CIP-002E: Skip unchanged computes across runs

> Revised 2026-12-31, while still Proposed. Part 1 is new, and wider than the title. Part 2 is
> the earlier proposal, with no change to its design.

**Repository:** `lawrennd/referia`. Part 1 is in referia only. For Part 2, the hashing change belongs in lynguine and the version field in vongole, so each will need its own sign-off, as CIP-002B did with lynguine CIP-0034.
**Order:** 3 of 5. Depends on CIP-002D. In `dods-pub-dialogue`, also depends on that study's CIP-0002. Acceptance waited for the run records of CIP-0030, which are now in place.

## Status

- [x] Proposed - Initial idea documented
- [ ] Accepted - Approved, ready to start work
- [ ] In Progress - Actively being implemented
- [ ] Implemented - Work complete, awaiting verification
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented
- [ ] Deferred - Postponed

## Summary

Two questions need a record of what a result was made from:

- **Is this stage, or this run, still what it was?** Part 1 records a hash of each file that a stage read and wrote, in the `run.yml` of the run. The same comparison then tells whether a variant is out of date, whether the primary run is, and whether an old run could be recreated.
- **Does this compute need to run again?** Part 2 records a hash of the values that went into each compute on each row. On the next run, the compute is skipped if nothing that went in has changed.

Both records are kept on disk, so they work across sessions. Part 1 can be built without Part 2.

## Motivation

`skip_filled` asks whether a value is present, not whether it is current. After a parameter change, that leaves a choice between keeping old results and recomputing everything. Extraction alone is about 22,500 LLM calls per prompt arm (CIP-002B).

The `inherit` chain cannot decide this. It is linear, so a change to σ² in `04_grain` would mark `05_shared`, `06_distance` and `08_temporal` as out of date. None of them uses σ².

Lynguine has an input hash (`memo: inputs`, CIP-001F), but it is not ready to be saved:

- It lasts for one session.
- It identifies a function by name only, so a code change is not noticed.
- It can give one hash to different data. Two 1,000-row pandas Series differing in one row matched, as did two object arrays of 3,072-value vectors differing in one value. Both are shortened to a printed summary before hashing.
- `refresh: true` bypasses it, and the study's compute buttons set that.

Regular numeric arrays, which is how embeddings reached `kmeans_by_kind` in testing, are hashed in full.

Whole files are a separate gap (checked 2026-12-31):

- **Only variants record what they read.** `stage_input_hashes` in `referia/assess/variants.py` refuses any folder that is not a variant. For the primary run, `referia status` can say that a stage is saved, but not that it is out of date.
- **Only the latest is kept.** The hashes are in the variant's `variant.yml`, and the next run replaces them.
- **Nothing hashes the outputs**, so a second run has nothing to be compared with.
- **Nothing reads a run's record back** to ask whether the run could be made again.

## Detailed Description

### Two levels

| | Part 1 | Part 2 |
|---|---|---|
| Hashes | Files | Values |
| One entry for | Each stage of a run | Each row and compute |
| Kept in | `_runs/<run_id>/run.yml` | `_runs/records/<stage>.parquet` |
| History | Every run | The latest run of each row |
| Answers | Is this stage out of date? Can this run be recreated? | Can this compute be skipped? |

Neither can replace the other. A file hash is too coarse to decide what to skip: any edit to the output of `04_grain` would rerun everything after it. A row hash says nothing about a file that no compute read, and is replaced when the row runs again.

## Part 1: Files read and written by a stage

### A run is not a variant

A variant is a place: a folder with its own settings and results. A run is an event in one folder, and one variant can have many runs. They stay separate, and share the code that hashes a stage's files and compares them.

The primary run is, in effect, a variant that changes nothing. It should have the same records as any other.

### What is recorded

Each stage in `run.yml` gains two blocks:

```yaml
stages:
- id: 03_cluster
  path: 03_cluster.md
  inputs:
    03_cluster.md: {role: config, sha256: 5f1c…}
    _data/03_cluster/parameters.yml: {role: parameters, values_sha256: 90ab…}
    _data/corpus/embeds.parquet: {role: store, sha256: 77de…}
    $CORPUS_DIR/index.csv: {role: store, sha256: 0c42…}
    reference.csv: {role: store, outside_study: true, sha256: e67d…}
  outputs:
    _data/corpus/codebook.parquet: {sha256: b813…}
```

- **Inputs** are hashed before the stage opens, and include those reached through `inherit`. This is what variants do now.
- **Outputs** are hashed after the stage saves.
- **The study's own code** is a third kind of input. `2026-12-30_study-code-changes-not-noticed` adds a `code` block for it, which the comparison should read as it does the others.
- **Paths** are relative to the study. No full path is recorded, so that the record can be shared (REQ-0021). This agrees with `2026-12-31_run-records-store-full-paths`. For a file outside the study:
  - If the config writes its path relative to the study, or starting with an environment variable, it is recorded as written. The variable is not expanded.
  - If the config writes a full path, or one starting with `~`, only the file's name and hash are recorded, marked `outside_study`. To compare it later, the file is found through the study's config as it is then. If the config no longer names such a file, it is `missing`. If a stage reads two such files with the same name, the entry holds both hashes.
- **Parameters** are hashed by value, not by file. Save can reformat the file, and a variant's copy is made from the primary's. The expected value for a variant is the primary's parameters with the variant's `set` applied.
- **A missing file** is recorded as missing, not left out.
- **Options not recorded today** are added: compute profile, candidate paths, accepted checks, and the first and last stage asked for.

The hashes also narrow the gap left by `dirty: true`. They cannot restore an uncommitted edit, but they do show whether a file is still the one that was used.

### One comparison

A new module, `referia/assess/stage_files.py`, holds two functions. `variants.py` is over 1,700 lines and should lose code by this, not gain it.

| Function | Does |
|---|---|
| `hash_stage_files(folder, stage)` | Hashes a stage's inputs or outputs, in any study folder |
| `compare_stage_files(recorded, now)` | Gives `same`, `different`, `missing` or `not_recorded` for each file |

`not_recorded` is never treated as `same`.

| Used for | Compares the recorded files with |
|---|---|
| Freshness of a variant | The primary's files now, or those of the variant it reuses |
| Freshness of the primary run | The study's files now |
| Checking an old run | The study's files now, or a snapshot that holds them |

`variants.py` keeps what is particular to variants: which stages a variant owns, and which file each shared input comes from.

### What `variant.yml` keeps

`run.yml` says what a run read. `variant.yml` says which run a stage's results are current with:

```yaml
stage_inputs:
  03_cluster: {run_id: run-20261231T0900-a1b2}
```

The difference matters when a run fills only the missing rows after an input has changed. Its `run.yml` records the new input, but the stage's other rows still hold old results. The pointer therefore stays where it is, as it does today.

The primary run needs the same pointers. They go in `_runs/current.yml`, with the `stale` and `needs_refresh` marks that variants have.

If the run that a pointer names has been deleted, the stage shows as unknown, never as current.

### Checking an old run

```
referia check-run --root . RUN_ID
```

reports each stage's inputs, outputs, code, parameters and package versions as the same, different, missing or not recorded. It changes nothing and makes no external calls. The details are in `2026-12-31_check-run-can-be-recreated`.

- Outputs that a later run has replaced are reported as such, not as different.
- Stages that call an outside service are named as not exactly repeatable.
- A different hash means a different file, not always different results. A parquet file can change when the library that writes it does.

### Not included: running it again

Running an old run again and comparing the results needs a separate folder that owns every stage and starts from the files of the recorded commit. The variant builder cannot do this: it refuses a variant with no changes, and it links to the study's present files. Some of its parts could be used. It may also repeat paid calls. It needs a CIP of its own, after this one.

## Part 2: Values read by a compute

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
- **Hash only whole stores and parameter files** (Part 1 without Part 2). Any edit to `04_grain`'s output would rerun everything after it.
- **Use Snakemake or DVC.** Mature, but both need the flow restated outside the referia configs, and both work on files rather than fields.
- **Cache LLM replies only.** Useful, but it does not cover clustering or permutation tests, and it would make the five free lens runs identical because they share a prompt.

- **Make every run a variant.** Each run would need its own folder and stores, which CIP-002F avoids, and "the results for k = 60" would no longer be in one place.
- **Leave the hashes in `variant.yml` and add them to `run.yml` too.** Less to change, but the two copies could disagree, and the primary run has no `variant.yml`.

## Implementation Plan

**Part 1**, which needs nothing from lynguine or vongole:

1. Move hashing and comparison out of `variants.py`, with no change in behaviour.
2. Record `inputs`, `outputs` and the missing options in `run.yml`, for every run from the command line or `RunButton`. This comes early because it cannot be filled in later.
3. Make `variant.yml` point to the run, and read older manifests as they are.
4. Keep the same pointers for the primary run, and show `out_of_date` for it in `referia status`.
5. Add `referia check-run`.

**Part 2:**

1. Fix hashing in lynguine, with tests for the two collisions above.
2. Carry the implementation version from vongole to the compute plan.
3. Write and read the per-stage record.
4. Apply the decision table in the runner, and show reasons in `--dry-run`.
5. Add `--adopt`.

## Backward Compatibility

**Part 1**

- Variants with hashes in `variant.yml` keep working. The hashes move to `run.yml` when each stage is next run.
- Runs made before this show `not_recorded`. Nothing is guessed.
- The primary run's stages show as `saved`, as now, until each has been run once.
- Runs take longer by the time needed to hash their files. Variants already pay for their inputs. The cost for the primary run should be measured on a large study before step 2 is merged.
- If `run.yml` is committed to a public repository, its hashes do not reveal a file's contents. They can confirm a guess about a very small file.

**Part 2**

Interactive use is unchanged. Session hashes change value, which has no lasting effect because they are not stored today.

## Testing Strategy

**Part 1**

- The existing tests for variant freshness and reuse pass without changes to what they expect. Those that read hashes from `variant.yml` directly will need to read `run.yml`.
- Editing a config, input store or parameter makes the primary stage that reads it, and those that follow, out of date.
- Reformatting a parameters file changes nothing.
- A run that fills only missing rows after an input changed does not make the stage current.
- A copy of the study at another path gives the same comparison.
- A config that names a file by its full path, or with `~`, leaves neither that path nor the user's name in the `inputs` and `outputs` of `run.yml`. A change to the file is still noticed.
- `check-run` never reports something as the same if it was not recorded, or if its file is gone.
- Deleting `_runs/` loses no results, and no stage is then shown as current.

**Part 2**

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

**Part 1**

- Should page buttons record file hashes? A page works on data loaded earlier, so hashing the files at the time of a press could describe the wrong version. Proposed: not at first. Record that they were not hashed, and do not move the pointer.
- Is one CIP right for both parts? Proposed: yes, while they share a record and are still being designed. If Part 1 is ready well before Part 2, split Part 2 off rather than hold Part 1 back.

**Part 2**

- Should a changed source with an unchanged version block an external compute rather than warn? Proposed: warn.
- Should the record be committed with the study? Proposed: no, because the stores it describes are not committed.

## Related Requirements

- REQ-0010: compute is stateless and stores hold the results
- REQ-0011: store status is visible to the reviewer
- REQ-001E: an analyst can see what is out of date, and why
- REQ-0021: an analyst can tell what a run used, and whether it could be made again (Part 1). Its "Later" criterion, running an old run again, is left to a further CIP

REQ-0010 rules out hidden "already run, skip" state. The record must therefore appear in store status, and deleting it must never lose results.

## Implementation Status

Part 1:

- [ ] Hashing and comparison in one module
- [ ] `inputs`, `outputs` and missing options in `run.yml`
- [ ] `variant.yml` points to the run
- [ ] Freshness of the primary run
- [ ] `referia check-run`

Part 2:

- [ ] lynguine: complete hashing
- [ ] vongole: version on registry entries
- [ ] Per-stage record
- [ ] Runner decisions and dry-run reasons
- [ ] `--adopt`

## References

- `referia/assess/variants.py` (`stage_input_hashes`, `record_stage_inputs`, `_shared_inputs`, `_content_hash`)
- `referia/assess/run_record.py`, `referia/assess/pipeline_state.py`
- lynguine `lynguine/assess/compute.py` (`plan`, `_jsonable_for_memo`, `_input_memo_digest`)
- vongole `vongole/registry.py` (`Spec.version`)
- lynguine CIP-001F, CIP-0034
