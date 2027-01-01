---
author: "Neil Lawrence"
created: "2026-12-23"
id: "002D"
last_updated: "2026-12-24"
status: "Implemented"
compressed: false
related_requirements: ["0010", "0018"]
related_cips: ["001D", "0023", "0024", "002A", "002B", "002E", "002F"]
tags:
- cip
- pipeline
- cli
- web
- compute
title: "referia run: execute a chained pipeline end to end"
---

# CIP-002D: `referia run`: execute a chained pipeline end to end

**Repository:** `lawrennd/referia`.
**Order:** 2 of 5. Can start alongside the study's CIP-0002. Blocks CIP-002E and CIP-002F.

## Status

- [x] Proposed - Initial idea documented
- [x] Accepted - Approved, ready to start work (2026-12-23)
- [x] In Progress - Actively being implemented
- [x] Implemented - Work complete, awaiting verification
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented
- [ ] Deferred - Postponed

## Summary

Add one engine that opens each stage of a study in order, runs its declared computes, saves, and moves on. Expose it as a `referia run` command and a `RunButton`. This CIP covers a single pipeline with its current parameters. Skipping unchanged work is CIP-002E, and parameter variants are CIP-002F.

## Motivation

Running a study means visiting each page, pressing buttons in the right order, saving, and opening the next page. A multiverse needs that sequence several times over.

The parts mostly exist. `WebReviewer` can be opened without a server, and `run_populate`, `run_populate_batch` and `save_flows` do the work. In a trial on synthetic data from `dods-pub-dialogue`, stages `03` to `08` were opened and saved from a script, with the k-means, shared-structure, distance and temporal computes run.

Three pieces are missing:

1. **The run-all loop sits inside a web handler.** `_run_populate_all_and_respond` selects rows, runs a batch and returns HTML, and the browser requests the next batch.
2. **Nothing says which buttons make up a run.** `02_embed` has both "Embed" and "Refresh all" for the same compute. `03_cluster` has a joint VQ fit that no later stage reads.
3. **Stage discovery ignores `inherit:`.** `discover_pipeline_edges` matches only declared store paths. On `dods-pub-dialogue` it finds 2 edges, although 12 of the 13 stages inherit from another.

## Detailed Description

### Name

`run`. "autoexec" suggests something that fires when a page loads, which this must never do.

### Declaring what a stage runs

A new top-level key lists PopulateButton fields in order:

```yaml
execute:
  - fit_kmeans_by_kind
  - label_clusters_llm
```

- The buttons remain the only definition of the compute; `execute` refers to them.
- `execute` is never inherited. Add it to the default ignore list alongside `compute` and `review`.
- A stage without `execute` is opened and saved, and nothing is run. The run reports this.
- `referia check` reports names that match no button.

Proposed lists for `dods-pub-dialogue`:

| Stage | `execute` |
|---|---|
| `01_chunk` | `_segment` |
| `02_extract` | `_extract_concern`, `_extract_benefit` |
| `02_embed` | `_embed` |
| `03_cluster` | `fit_kmeans_by_kind`, `label_clusters_llm` |
| `04_grain` | `group_lenses_llm`, `fit_ppca_soft_weights` |
| `05_shared` | `compute_shared` |
| `06_distance` | `compute_distance` |
| `07_fingerprint` | `compute_fingerprint` |
| `08_temporal` | `compute_temporal` |

`00_fetch` is left out so that a run never downloads documents by surprise.

### Order

Extend `discover_pipeline_edges` to add an edge from each stage's `inherit` parent, as well as the store edges it finds now. Sort the result so that parents come first, and refuse cycles.

This graph decides **load order only**. It is too coarse to decide what needs recomputing, because a stage inherits from its predecessor whether or not it uses the predecessor's results.

Every ancestor must have saved its output, even when it is not used. In the trial, `05_shared` failed to open until `04_grain` had saved `lenses.yml`.

### The engine

New module `referia/assess/runner.py`:

```
for stage in ordered stages:
    open the stage fresh from disk
    for field in execute:
        run all rows (corpus-grain stages have one)
        flush after each batch
    save
    stop if any row failed
```

- Move row selection, batching and flushing out of `routes.py` into this module. The existing populate-all route then calls it, so there is one implementation.
- Runs cover every row, not the rows left visible by a page filter.
- Before the first button, a run works out the top-level `compute:` entries that keep a value up to date (`refresh: true` or `memo: inputs`) for every record, whatever the page's layout and even if every button is `grain: corpus`. Entries that only fill in blanks are not run for records that nobody has opened. Pre-computes are not run. An entry that calls an `external` function, or one whose effect is not known, is run for the first record only and named in a warning; an `inline_list` still runs it for every record, as it does on a page. A record that raises is a failed row; one that fails with `on_error: empty` is a warning, and a variant's stage does not then count as current. `--dry-run` does the same work without saving.
- `skip_filled`, `skip_empty`, `refresh_if`, `batch` and `concurrency` keep their meanings. Since #128, "… all" also runs filled rows whose Refresh box is ticked, and a run does the same. A ticked row whose `skip_empty` input is empty has its old result cleared if the stage's own check marked it, and is kept with a warning if not.
- `grain: corpus` (button `args`) marks a button whose compute reads whole columns and writes singleton outputs, such as clustering or lens grouping. A run visits the first row only, which avoids a per-row precompute that scales with the table size. The default, `grain: row`, is unchanged.
- `--dry-run` counts ticked rows, because ticks left in a saved store would otherwise cause unexpected LLM calls.
- `--dry-run` and the run page count a button as external if any function it calls is, including those in `function_args`. Functions that declare no effect are named, and their rows are counted apart as unknown. They do not ask for confirmation, except in a stage that cannot be counted yet, where only the built-ins in `LOCAL_BUILTIN_FUNCTIONS` are taken to be local.
- A failed row stops the run after its stage has saved. `--allow-partial` continues and lists the failures.

### Runs and a running server

These rules apply to every run, whether it starts from the command line or from `RunButton`.

- **One run at a time.** The engine takes a lock file per study root and refuses to start while it is held. Both entry points use the same lock.
- **No stale pages.** The server's page cache (`_get_cached_reviewer`) is keyed on the config file's modification time only. A run writes stores, not configs, so an open page would keep serving old data, and a later Save could overwrite the run's results. The engine therefore writes a run marker under the study root when each stage saves and when the run ends. The cache key includes that marker, so the next request rebuilds the page. A marker on disk works when the server and the run are separate processes, which they are for both entry points.
- **Saves during a run.** While the lock is held, Save on a page belonging to a stage the run has not yet finished is refused with a message naming the run. Pages for stages the run has already finished are rebuilt from disk before they can be saved.

### Starting part-way

- `--from STAGE` runs `STAGE` and every later stage up to `--to`. Earlier stages are opened, not run, so each must already have saved output. If any lacks it, the run stops before calling anything and names the missing stages.
- `--only STAGE` is `--from STAGE --to STAGE`.
- `--to STAGE` without `--from` starts at the first stage with an `execute` list.
- `--dry-run` reports missing ancestor outputs as well as row counts.

### Command

```
referia run --root . --to 08_temporal [--from STAGE] [--only STAGE]
            [--dry-run] [--refresh] [--allow-partial] [--yes]
            [--compute-profile development --candidate-path _compute]
```

`--dry-run` prints the stages, the computes and the number of rows that would call an external service. A run that would make external calls asks for confirmation unless `--yes` is given.

### Button

`RunButton` starts the same engine as a separate process and polls a status file, so closing the browser does not stop it. The page shows the current stage, rows done and failures.

- It shows the dry-run counts and asks for confirmation first.
- It uses the lock and run marker described under *Runs and a running server*.

## Alternatives considered

- **A study script that calls the computes.** Quick, but it moves the flow out of the configs, which the DODS tenets rule out.
- **Run every PopulateButton on the page.** No new key, but it would run the refresh and optional buttons too.
- **Have the browser visit each page.** Reuses the current loop, but a closed tab ends the run.

## Implementation Plan

1. Add `inherit` edges to discovery, with tests on both dialogue studies.
2. Extract the batch loop into `runner.py`; keep the web route's behaviour unchanged.
3. Add `execute`, its checks and its exclusion from inheritance.
4. Add the lock, the run marker in the page-cache key, and the Save guard.
5. Add `referia run`, including `--dry-run` and the `--from` checks.
6. Add `RunButton`.
7. Add `execute` lists to `dods-pub-dialogue`.

## Backward Compatibility

Studies without `execute` behave as they do now. Discovery will return more edges, so the diagram in `dods-ai-dialogue` may gain arrows.

## Testing Strategy

- Discovery on `dods-pub-dialogue` returns every inherit link and keeps the two store edges.
- A synthetic study runs end to end with stub LLM and embedding calls. Its stores match those from pressing the buttons by hand.
- The existing populate-all tests pass unchanged.
- A failing row stops the run and leaves earlier stages saved.
- A second run is refused while one is active, whichever entry point started either.
- After a command-line run, a page already open in a running server serves the new data.
- Save on an unfinished stage's page is refused during a run.
- `--from` with an ancestor that has never saved stops before any compute is called.

## Risks

- **Old results can look current.** Until CIP-002E, `skip_filled` keeps a filled row even when its parameters have changed. `--refresh` is the safe choice after a change, and the documentation must say so.
- **`02_embed` in `dods-pub-dialogue`.** It does not pick up changed phrases until that study's CIP-0002 is done, so a full run after re-extraction would carry on with old ones.
- **Unsaved edits.** A run reads from disk, so edits left unsaved in a browser are not included.

## Related Requirements

- REQ-0010: dialogue analysis runs from chained referia configs
- REQ-0018: rolling populate-all batches

## Implementation Status

- [x] Inherit edges in discovery
- [x] Shared batch loop
- [x] `execute` key and checks
- [x] Lock, run marker and Save guard
- [x] `referia run`
- [x] `RunButton`
- [x] Study `execute` lists

The referia work is complete ([#132](https://github.com/lawrennd/referia/pull/132), [#133](https://github.com/lawrennd/referia/pull/133), [#134](https://github.com/lawrennd/referia/pull/134), [#135](https://github.com/lawrennd/referia/pull/135)). The study `execute` lists belong to `dods-pub-dialogue`.

2026-12-24: the study's stage pages (`02_extract`, `02_embed`, `03_cluster`, `04_grain`, `05_shared`, `06_distance`, `07_fingerprint`, `08_temporal`) now declare `execute:` lists, so this CIP is Implemented. It closes after a full `referia run` of the study is checked against the hand-pressed stores.

## References

- `referia/web/routes.py` (`_run_populate_all_and_respond`, `_get_cached_reviewer`)
- `referia/assess/web_review.py` (`run_populate`, `run_populate_batch`, `save_flows`)
- `referia/assess/compute/pipeline.py` (`discover_pipeline_edges`)
- `referia/config/interface.py` (`_process_parent`)
- DODS tenet: configs carry the flow
