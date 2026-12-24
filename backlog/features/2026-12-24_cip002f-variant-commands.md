---
id: "2026-12-24_cip002f-variant-commands"
title: "referia run --variant / --all-variants and referia variants"
category: "features"
status: "Ready"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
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

- [ ] `--variant k60 --to 08_temporal --dry-run` lists stages from `03_cluster` only.
- [ ] `--all-variants --dry-run` reports external call counts per variant and in total.
- [ ] `--variant` and `--all-variants` together is an argument error.
- [ ] `variants clean` removes the folder and leaves every primary store intact.

## Related

- CIP: 002F (Implementation Plan step 5; "Commands")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.
