---
id: "2026-12-24_cip002f-serve-variants"
title: "Skip _variants in page discovery; serve a variant with the study's code"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-folder-builder"
related_cips:
  - "002F"
---

# Task: Page discovery and serving for variants

## Description

1. Add `_variants` to `_SKIP_DIR_NAMES` in `referia/config/permalinks.py`, so
   `iter_markdown_under` (used by `build_permalink_tree` and `referia check`)
   does not find the linked configs and report duplicate permalinks. Check that
   the hub and `_render_directory_listing` in `referia/web/routes.py` also skip it.
2. Add a `--project-root DIR` option to `referia serve`, passed through to
   `ReviewerWeb(project_root=...)` in `web_review.py`, so a variant folder can be
   served as the root while candidate code under the study's `_compute` resolves
   against the study root. Do not loosen the existing check that candidate paths
   stay inside the allowed roots.

## Acceptance Criteria

- [x] With `_variants/k60` present, serving the study root lists each page once and raises no duplicate-permalink error.
- [x] `referia check` on the study root ignores `_variants`.
- [x] `referia serve --root _variants/k60 --project-root .` loads the study's candidate code.
- [x] Without `--project-root`, a linked `_compute` is still rejected.

## Related

- CIP: 002F (Implementation Plan step 4; "Serving pages")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Completed. `_variants` is skipped by `iter_markdown_under` (permalink pages) and
by `iter_configs` (hub, directory listings, `check`, `migrate`). `referia serve`
and `create_app` take `--project-root` / `project_root`; it is added as the last
allowed root and used as the confinement root for candidate paths, which are
still checked against it. In path mode a variant folder's config links may lead
into its primary study (named in `variant.yml`), and nowhere else; the reviewer
keeps the variant folder as its directory, so saves stay in the variant.
Tests: `tests/test_cip002f_serve_variants.py`.
