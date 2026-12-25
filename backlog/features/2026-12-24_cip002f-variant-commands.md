---
id: "2026-12-24_cip002f-variant-commands"
title: "referia run --variant / --all-variants and referia variants"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-runner-write-guard"
  - "2026-12-24_cip002f-save-refuses-links"
related_cips:
  - "002F"
---

# Task: Variant commands

## Description

In `referia/cli.py`:

- `referia run --variant NAME`: build (or refresh) the variant folder, then run
  it with `--from` defaulting to the variant's first changed stage. Other `run`
  options (`--to`, `--refresh`, `--dry-run`, `--yes`, …) behave as for the
  primary run.
- `referia run --all-variants`: run every variant one after another (LLM rate
  limits are shared), stopping at the first failure unless `--allow-partial`.
- `--dry-run` with either option reports, per variant, the stages to run and the
  expected number of external calls.
- `referia variants --root . list`: name, first changed stage, mode, last run
  and state. `referia variants --root . clean NAME`: remove the variant folder
  after confirmation, never following links.

## Acceptance Criteria

- [x] `--variant k60 --to 08_temporal --dry-run` lists stages from `03_cluster` only.
- [x] `--all-variants --dry-run` reports external call counts per variant and in total.
- [x] `--variant` and `--all-variants` together is an argument error.
- [x] `variants clean` removes the folder and leaves every primary store intact.

## Related

- CIP: 002F (Implementation Plan step 5; "Commands")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Completed. `referia run` gains `--variant NAME`, `--all-variants` (mutually
exclusive) and `--variants-file`; both build or refresh the folders first, also
on `--dry-run`, keeping each folder's existing link/copy mode. `--all-variants`
plans every variant before running any, asks once for the total external calls,
runs them in turn and stops at the first failure unless `--allow-partial`;
`--run-id` is refused with it. `--root` must be the primary study. Dry-run JSON
for `--all-variants` is `{"variants": [...], "n_external_rows": total}`, and
plan JSON now carries `variant`. `referia variants list|clean` reports each
variant's first changed stage, mode, last run and state (folders no longer
declared are shown too) and removes a folder after confirmation (`--yes`),
refusing a link, a folder without `variant.yml`, or one with an active run;
links are removed, not their targets. The run-summary reader moved from
`stage_checks` to `run_record` (`iter_run_summaries`, `run_started_key`,
`latest_run_summary`). Tests: `tests/test_cip002f_variant_commands.py`
(the acceptance example uses the two-stage fixture: `--variant z --to 02_more`
lists `02_more` only).
