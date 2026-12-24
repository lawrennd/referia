---
id: "2026-12-24_cip002f-variants-file"
title: "Read and check variants.yml; find each variant's first changed stage"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002F"
---

# Task: Read and check `variants.yml`

## Description

Add `referia/assess/variants.py` with:

- `load_variants(study_root) -> list[Variant]`, reading the study's variants file
  (default location `_data/10_multiverse/variants.yml`, CIP-002F open question 1).
  Each `Variant` has a `name` and a `set` mapping `{stage: {parameter: value}}`.
- `check_variants(study_root, variants, plan)`: raises `VariantError` for an unknown
  stage, an unknown parameter (one not present in that stage's
  `parameters.yml`), a duplicate name, or a name that is not a safe folder name.
- `first_changed_stage(variant, plan) -> str | None`: the earliest stage in pipeline
  order (from `plan_run` / `select_run_stages` in `pipeline_run.py`) with a
  changed parameter. `None` when the variant changes nothing.
- `owned_stages(variant, plan)`: the first changed stage and its descendants.

## Acceptance Criteria

- [x] The four-variant example from CIP-002F loads; `k60` starts at `03_cluster`, `prompt_b` at `02_extract`.
- [x] Unknown stage, unknown parameter, duplicate name and unsafe name each raise `VariantError` naming the offending entry.
- [x] A variant that sets a parameter to its current value has no first changed stage.
- [x] A study with no variants file returns an empty list.

## Implementation Notes

Pipeline order comes from the existing stage edges; do not re-derive it. The grid
is written out by hand, so there is no expansion logic.

## Related

- CIP: 002F (Implementation Plan step 1)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

Implemented in `referia/assess/variants.py` with tests in
`tests/test_cip002f_variants_file.py`. The functions take a `StudyStages`
(stage order, edges and frontmatter from `load_study_stages`) rather than a
`RunPlan`, because building a `RunPlan` opens every stage table. Parameter
values are read from each stage's `parameters` store; a list of records is
narrowed with the block's `index` and `select`. A variant may also not touch
a stage that has no parameters store.
