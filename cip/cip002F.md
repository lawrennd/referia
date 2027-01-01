---
author: "Neil Lawrence"
created: "2026-12-23"
id: "002F"
last_updated: "2026-12-30"
status: "In Progress"
compressed: false
related_requirements: ["0010"]
related_cips: ["0022", "0023", "002D", "002E", "0030"]
tags:
- cip
- pipeline
- multiverse
- parameters
- stores
title: "Variant folders: run a pipeline under different parameters"
---

# CIP-002F: Variant folders: run a pipeline under different parameters

**Repository:** `lawrennd/referia`.
**Order:** 4 of 5. Depends on CIP-002D. Works without CIP-002E, but restarting is then less efficient. Scheduled before CIP-002E. Accepted on 2026-12-24 after CIP-0030 closed; its run records and snapshots are in place.

## Status

- [x] Proposed - Initial idea documented
- [x] Accepted - Approved, ready to start work
- [x] In Progress - Actively being implemented
- [ ] Implemented - Work complete, awaiting verification
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented
- [ ] Deferred - Postponed

## Summary

Let a study declare named variants, each a small set of parameter changes. Each variant gets its own folder, which shares every store before the first changed stage and owns every store from that stage on. The primary run stays where it is.

## Motivation

Stage outputs have fixed paths, so running with k = 60 overwrites the results for k = 75. Copying the study for every configuration would work, but would mean 600 copies in `dods-pub-dialogue`, most of them identical.

Only choices that alter a costly stage need their own folder:

| Choice | Needs a folder? | Why |
|---|---|---|
| Prompt arm, k | Yes | Changes extraction or clustering, and everything after |
| Lens run, σ² rule | No | `04_grain` already computes every arm in one pass |
| Baseline, threshold | No | Cheap to vary on finished results |

For that study, this means **four variant folders plus the primary run**, not 600.

## Detailed Description

### Declaring variants

```yaml
# _data/10_multiverse/variants.yml
- name: k60
  set: {03_cluster: {n_vq: 60}}
- name: k90
  set: {03_cluster: {n_vq: 90}}
- name: prompt_b
  set: {02_extract: {prompt_variant: B_broader}}
- name: prompt_c
  set: {02_extract: {prompt_variant: C_no_decon}}
```

Names are chosen by the analyst and used as folder names. Unknown stages or parameters are errors. The grid is written out rather than generated, so the cost is visible in the file.

### Folder contents

```
_variants/k60/
  *.md                          links to the stage configs
  _data/03_cluster/parameters.yml    real file, n_vq: 60
  _data/04_grain/parameters.yml      real file, same values as the primary (owned stage)
  _data/02_extract/parameters.yml    link (stage the variant does not own)
  _data/corpus/phrases.parquet       link to the primary run
  _data/corpus/codebook.parquet      real file, owned by k60
  _data/corpus/...                   real files for later stages
```

- The **first changed stage** is the earliest stage with a changed parameter. Its outputs, and those of every later stage, are real files. (Amended 2026-12-30: this holds for every changed stage and the stages that follow from it, also when the changed stages do not follow from one another.)
- Each of those stages also has its own `parameters.yml`, even where the variant changes no value, because Save writes that file along with the output. It is made again from the primary's file on each build. (Amended 2026-12-25; it was a link, so Save refused every owned stage after the first.)
- Earlier stores are links, so all variants with the same prompt share one set of extracts and embeddings.
- Stage configs are the same files as in the primary run. No page needs to know about variants.

This was tried on synthetic data with two values of k, with links for the shared stores and candidate code loaded from the study root. Each folder received its own codebook and later stores, and the primary corpus folder gained no files. LLM, lens and fingerprint computes were not part of the trial.

### Protecting shared stores

Saving to a linked file would overwrite the primary run. So:

- the runner refuses to run a stage before a variant's first changed stage
- before saving, it checks that every file to be written is real and inside the variant folder
- after a run, it confirms that the linked stores have not changed

The save functions themselves should also refuse to write through a link that leaves the variant folder, because a reviewer could open a variant page and press Save.

### Keeping variants current

A variant records the hashes of its shared inputs. These are the config, stores and parameters each owned stage reads, including those it reaches through `inherit`, less anything the variant owns. If the primary run changes, the variant is reported as out of date and is not used until it is rerun. The hashes of the study's own source files that each stage's candidates use (CIP-002A) are recorded as well, so editing that code makes the stage out of date.

The same applies when a variant's own settings change. Until the folder is rebuilt, the variant is out of date with `variants.yml`. After a rebuild, the stages that hold rows from the old settings are listed under `needs_refresh` in `variant.yml` and become current only when run with `--refresh`. Stages before the earliest changed setting keep their records. (Added 2026-12-25.)

### Run records and snapshots

With CIP-0030, each variant folder has its own `_runs/` and `_snapshots/`, beside its own `_data/`. A variant's `run.yml` names the primary run whose stores it shares, and its snapshots copy only the stores it owns. Checks with `max_change` compare a variant with its own earlier accepted runs, never with the primary run.

### Serving pages

Permalink mode scans the whole study root and raises an error when two pages share a permalink. Linked configs would trigger that, so `_variants` must be skipped by the page scan, and by the hub and directory listings. To browse a variant, serve its folder as the root.

Serving also needs the study's candidate code. Referia refuses a candidate path that resolves outside the served root, so a linked `_compute` folder is rejected. This happened in testing. Add an option to name the study root as the project root when serving a variant, rather than copying the code or loosening the check.

### Commands

```
referia run --root . --variant k60 --to 08_temporal
referia run --root . --all-variants --to 08_temporal --dry-run
referia variants --root . [list | clean NAME]
```

Variants run one after another at first, because LLM rate limits are shared.

### Privacy and size

Variant folders contain extracted phrases, so `_variants/` must be added to `.gitignore` before the first run. Ignoring `_variants/` also covers each variant's `_snapshots/`. Each prompt variant needs its own extracts and embeddings; an earlier `embeds.parquet` for this study was about 620 MB (CIP-002B). The k variants share those files. `--dry-run` should report the expected number of external calls.

## Alternatives considered

- **Add the parameters to each filename** (`codebook_k60.parquet`). Every stage would need templated paths, and pages would have to know about variants.
- **Add a variant column to every store.** Changes the grain of every stage and rewrites large files for each addition.
- **Folders named by hash.** Exact and collision-free, but unreadable. CIP-002E's record gives the same safety with readable names.
- **Git branches.** The stores are not committed, so branches would not separate them.
- **Full copies.** Safe and simple. Kept as a fallback for systems where links are unavailable.

## Implementation Plan

1. Read and check `variants.yml`; find each variant's first changed stage.
2. Build folders with links, or copies where links are unavailable.
3. Add write protection in the runner and the save functions.
4. Exclude `_variants` from page discovery.
5. Add `--variant`, `--all-variants` and `referia variants`.
6. Report variants whose shared inputs have changed.

## Backward Compatibility

Studies without a variants file are unaffected. Primary store paths do not change.

## Testing Strategy

- Two variants of a synthetic study leave every primary file byte-identical.
- Saving an upstream page inside a variant is refused.
- A variant with no parameter changes gives the same results as the primary run.
- Changing a primary store marks the affected variants out of date.
- The server starts and lists each page once when `_variants` exists.
- Copy mode and link mode give the same results.

## Open questions

- Where should `variants.yml` live? Proposed: with the multiverse stage, since that stage reads it.
- Are links reliable where the studies are kept, for example on a synced drive? If not, copy mode should be the default there.

## Related Requirements

- REQ-0010: dialogue analysis runs from chained referia configs

## Implementation Status

- [x] Variant file and checks
- [x] Folder builder
- [x] Write protection (runner checks and saving functions refuse links leaving the variant folder)
- [x] Page discovery exclusion and serving (`_variants` skipped by page scans, hub and `check`; `referia serve --project-root`; a variant's config links may lead to its primary study)
- [x] Commands (`referia run --variant/--all-variants`, `referia variants list|clean`)
- [x] Out-of-date reporting
- [x] Own `parameters.yml` for each owned stage (bug, 2026-12-25)
- [x] Out-of-date reporting covers inherited stores and changed settings, and ignores reruns that compute nothing (bugs, 2026-12-25)

## References

- `referia/config/permalinks.py`
- `referia/assess/web_review.py` (`allowed_roots`, `project_root`)
- DODS tenet: stores are read or written, never both
