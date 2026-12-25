---
id: "2026-12-24_cip002f-save-refuses-links"
title: "Save refuses to write through a link that leaves the variant folder"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-folder-builder"
related_cips:
  - "002F"
---

# Task: Save guard for linked stores

## Description

A reviewer can open an upstream page inside a variant and press Save, which would
overwrite the primary run through a link. Add one helper, for example
`assert_writable_store(path, study_root)`, that raises when *path* is a link
(or lies under one) resolving outside the served variant folder. Call it from the
referia save path used by both the web `save` route (`referia/web/routes.py`) and
the runner, so the rule lives in one place in referia rather than in lynguine.

The web route returns a clear error message rather than a stack trace.

## Acceptance Criteria

- [x] Saving an upstream page while serving a variant folder is refused and nothing is written.
- [x] Saving an owned stage in the variant succeeds.
- [x] Saving in the primary study is unaffected.
- [x] The web response explains that the store is shared with the primary run.

## Related

- CIP: 002F (Implementation Plan step 3; "Protecting shared stores")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Completed. `assert_writable_store` and `find_variant_root` live in `referia/assess/variants.py`.
`WebReviewer.save_flows` and `save_cache_flows` call the guard for every writable store; the runner
pre-check and `write_stage_records` reuse it. The web `/save` route returns a "Save refused ... shared
with the primary run" message (file name only; detail goes to the log). Tests in
`tests/test_cip002f_save_refuses_links.py`; full suite passes.
