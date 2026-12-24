---
id: "2026-12-24_cip002f-serve-variants"
title: "Skip _variants in page discovery; serve a variant with the study's code"
category: "features"
status: "Ready"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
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

- [ ] With `_variants/k60` present, serving the study root lists each page once and raises no duplicate-permalink error.
- [ ] `referia check` on the study root ignores `_variants`.
- [ ] `referia serve --root _variants/k60 --project-root .` loads the study's candidate code.
- [ ] Without `--project-root`, a linked `_compute` is still rejected.

## Related

- CIP: 002F (Implementation Plan step 4; "Serving pages")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.
