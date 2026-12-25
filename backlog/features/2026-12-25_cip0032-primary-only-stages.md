---
id: "2026-12-25_cip0032-primary-only-stages"
title: "`variants: primary_only` stage marker"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0032"
---

# Task: `variants: primary_only` stage marker

## Description

A stage can declare `variants: primary_only` in its frontmatter. Such a stage
runs in the primary study only; variant folders link it and never own it
(CIP-0032, "`variants: primary_only` marker").

## Acceptance Criteria

- [x] `is_primary_only(meta)` and `primary_only_stages(stages)` in `variants.py`; any other value of the `variants` key raises `VariantError`.
- [x] `owned_stages` omits primary-only stages.
- [x] `check_variants` rejects a `set` on a primary-only stage, and a primary-only stage with a descendant the variant would own.
- [x] `plan_run` in a variant folder skips primary-only stages by default and refuses `--only`, `--to` and `--from` that name one, with a message saying the stage is primary-only. `--all-variants` therefore skips it.
- [x] `variant_freshness` reports a built variant whose manifest still owns a now primary-only stage as out of date, naming the stage.
- [x] Tests for each of the above, including a study-shaped fixture.

## Implementation Notes

The marker is read from `stages.metas[sid]["meta"]`, which already carries the
whole frontmatter. No frontmatter validation exists elsewhere, so the new key
needs none beyond its own value check.

## Related

- CIP: 0032

## Progress Updates

### 2026-12-25
Created and started.

### 2026-12-25
Implemented and tested.
