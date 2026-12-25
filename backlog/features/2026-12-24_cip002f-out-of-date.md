---
id: "2026-12-24_cip002f-out-of-date"
title: "Report variants whose shared inputs have changed"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-runner-write-guard"
  - "2026-12-24_cip002f-variant-commands"
related_cips:
  - "002F"
---

# Task: Out-of-date variants

## Description

When a variant run finishes, record in `variant.yml` the sha256 of each linked
(shared) store and parameters file it read. Add
`variant_status(study_root, name) -> "current" | "out_of_date" | "not_run"`,
comparing the recorded hashes with the primary files now.

`referia variants list` shows the status and the changed files. `--all-variants`
reports out-of-date variants; a stale variant's results are not treated as
current until it is rerun (it is rerun from its first changed stage, or from the
earliest stage whose shared input changed if that is later).

## Acceptance Criteria

- [x] Changing a primary store upstream of `03_cluster` marks `k60` and `k90` out of date.
- [x] Changing a store downstream of a variant's first changed stage does not mark it out of date.
- [x] Rerunning the variant returns it to `current`.

## Related

- CIP: 002F (Implementation Plan step 6; "Keeping variants current")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Implemented. Each owned stage records, in `variant.yml` under `stage_inputs`,
the hashes of the shared inputs it read: its stage config, the stores it reads
that no owned stage writes, and its parameters file (the primary's file when
the variant changes that stage's parameters). A stage is recorded only when it
saved with no failed rows, and, if its inputs changed since its last record or
an upstream owned stage reran, only when run with `--refresh`, since filled rows
would otherwise keep results computed from the old inputs. Recording a stage
marks its owned descendants as needing a rerun.

`variant_freshness(folder)` and `variant_status(study_root, name)` compare the
records with the primary files now; `plan_run` starts a variant at the earliest
stale owned stage when that is later than its first changed stage.
`referia variants list` shows the status and changed files; `referia run
--variant/--all-variants` reports out-of-date variants (with a `--refresh`
hint) and each variant's status after it runs. Rebuilding a folder keeps the
records unless the variant's parameter changes differ, and copy mode now
refreshes copies whose primary content changed.

Tested in `tests/test_cip002f_out_of_date.py` on the two-stage fixture study
(`a.csv` upstream of the variant's `02_more`, `b.csv` downstream), not on the
`03_cluster` k60/k90 study named in the first criterion.
