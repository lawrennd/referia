---
id: "2026-12-24_cip002f-folder-builder"
title: "Build variant folders with links, or copies where links are unavailable"
category: "features"
status: "Ready"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-variants-file"
related_cips:
  - "002F"
---

# Task: Variant folder builder

## Description

Add `build_variant_folder(study_root, variant, plan, *, mode="link") -> Path` to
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

- [ ] Building `k60` on a synthetic study gives links for the configs and upstream stores and a real `03_cluster/parameters.yml` with `n_vq: 60`.
- [ ] The primary study gains no files apart from `_variants/`.
- [ ] Copy mode produces the same layout with real files.
- [ ] Building is refused when `_variants/` is not git-ignored.
- [ ] Rebuilding keeps existing owned stores.

## Related

- CIP: 002F (Implementation Plan step 2; "Privacy and size")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.
