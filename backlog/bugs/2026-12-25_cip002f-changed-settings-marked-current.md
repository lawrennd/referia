---
id: "2026-12-25_cip002f-changed-settings-marked-current"
title: "Editing a variant's settings leaves its old results marked current"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-25"
category: "bugs"
related_cips: ["002F", "0032"]
owner: "Neil Lawrence"
dependencies: ["2026-12-25_cip002f-freshness-misses-inherited-stores"]
tags:
- backlog
- variants
- freshness
---

# Task: Do not call results current after a variant's settings change

## Description

Changing `k60` in `variants.yml` from `n_vq: 17` to `n_vq: 11` on a variant that
has already run goes wrong twice:

1. Until the folder is rebuilt, `referia variants list` still reports `current`.
   Freshness compares the folder with its own manifest, never with `variants.yml`.
2. `referia run --variant k60` rebuilds the folder and drops the input records.
   Without `--refresh`, filled rows are skipped, nothing is recomputed, and each
   stage is recorded as `current`. The results are still those for 17 clusters.

Dropping every record has a second effect. Adding `variants: primary_only` to a
finished stage changes the list of owned stages, so the whole variant goes back
to `not_run` although its results have not changed.

## Acceptance Criteria

- [x] Before a rebuild, a variant whose declared values differ from its folder is `out_of_date`, and the reason names the stage.
- [x] After a rebuild, a run without `--refresh` does not make an affected stage `current`; a run with `--refresh` does.
- [x] Stages before the earliest changed setting keep their records.
- [x] Marking a finished stage `primary_only` keeps the records of the other stages.
- [x] A variant that has never run becomes `current` on its first run without `--refresh`.
- [x] A stage that becomes owned does not start from the primary's linked or copied output.

## Implementation Notes

Compare the values a variant gives each stage, not the text of `set`, so
declaring a value the primary already has is not a change. Keep the list of
stages that need a refresh in `variant.yml`.

## Related

- CIP: 002F ("Keeping variants current"), 0032
- Task: 2026-12-24_cip002f-out-of-date

## Progress Updates

### 2026-12-25

Task created.

Fixed. `variant_statuses` compares each folder with its declaration
(`_against_declaration`), and `build_variant_folder` carries over only the
records that still apply (`_carry_over`). `variant_status` now also reads the
declaration. A rebuilt variant with no current stage stays `not_run`, as before,
with the reason in `changed`. Tests are in
`tests/test_cip002f_changed_settings.py`.
