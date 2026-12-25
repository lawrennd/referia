---
id: "2026-12-24_cip002f-folder-builder"
title: "Build variant folders with links, or copies where links are unavailable"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-variants-file"
related_cips:
  - "002F"
---

# Task: Variant folder builder

## Description

Add `build_variant_folder(study_root, variant, stages, *, mode="link") -> Path` to
`referia/assess/variants.py`. It creates `_variants/<name>/` as described in
CIP-002F "Folder contents":

- stage markdown configs: links to the primary files;
- `_data/<stage>/parameters.yml`: a real file with the variant's values for
  changed stages, links otherwise;
- stores written by stages before the first changed stage: links to the primary
  stores;
- stores of owned stages: absent until the variant runs, then real files.

`mode="copy"` copies instead of linking (fallback for systems or synced drives
where links are unreliable; CIP-002F open question 2). Rebuilding is idempotent
and never touches owned stores that already exist.

Before building, refuse unless `_variants/` is git-ignored, reusing the check in
`snapshots._check_git_ignored`. Write `_variants/<name>/variant.yml` recording the
variant, the mode, and the primary run root whose stores it shares, so the
CIP-0030 `run.yml` can name it.

## Acceptance Criteria

- [x] Building `k60` on a synthetic study gives links for the configs and upstream stores and a real `03_cluster/parameters.yml` with `n_vq: 60`.
- [x] The primary study gains no files apart from `_variants/`.
- [x] Copy mode produces the same layout with real files.
- [x] Building is refused when `_variants/` is not git-ignored.
- [x] Rebuilding keeps existing owned stores.

## Related

- CIP: 002F (Implementation Plan step 2; "Privacy and size")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Completed. `build_variant_folder(study_root, variant, stages, *, mode="link")` is in `referia/assess/variants.py`. Notes for the tasks that follow:

- It takes a `StudyStages` (from `load_study_stages`) rather than a `RunPlan`, for the reason given in the previous task.
- Links are relative, so a study folder can be moved. A shared store that does not yet exist in the primary run is skipped, and a later rebuild picks it up.
- Besides configs and stores, it links `_runs/records/<stage>.parquet` for stages the variant does not own. Each variant's other `_runs/` content is real.
- Real files already in the variant folder (owned stores, or earlier copies) are never overwritten. Existing links are refreshed. `parameters.yml` for changed stages is always rewritten from the primary file plus the variant's values.
- Refused before writing anything: an unsafe name, a variant that changes no value, a store path that climbs out of the study root, an owned stage whose output or parameters path is absolute, and `_variants/` not ignored by git.
- The git check moved into `snapshots.git_ignores`, which `_check_git_ignored` now uses too.
- `variant.yml` records `name`, `mode`, `primary_root`, `first_changed_stage`, `owned_stages` and `set`. Hashes of shared inputs are left to the out-of-date task.
