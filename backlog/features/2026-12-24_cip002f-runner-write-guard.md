---
id: "2026-12-24_cip002f-runner-write-guard"
title: "Runner protects shared stores when running a variant"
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

# Task: Runner write protection for variants

## Description

When `execute_run` in `referia/assess/pipeline_run.py` runs with a variant folder
as its root (detected by `variant.yml`):

- refuse to run any stage before the variant's first changed stage;
- before each stage saves, check that every output path is a real file (or not
  yet created) whose resolved path lies inside the variant folder;
- after the run, re-hash the linked stores and fail the run if any changed.

The run record (`run_record.RunRecord`) for a variant names the primary run root
it shares stores with. Snapshots (`snapshots.snapshot_before_run`) copy only the
stores the variant owns. `max_change` checks compare with the variant's own
earlier accepted runs.

## Acceptance Criteria

- [x] Running a variant from a stage before its first changed stage raises `PipelineRunError`.
- [x] A stage whose output resolves to a linked primary store is refused before writing.
- [x] Two variants run on a synthetic study leave every primary file byte-identical.
- [x] A variant's `run.yml` names its primary root; its snapshot contains only owned stores.
- [x] A variant with no parameter changes gives the same results as the primary run.

## Related

- CIP: 002F (Implementation Plan step 3; "Protecting shared stores"; "Run records and snapshots")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.

### 2026-12-25

Implemented in `pipeline_run.py` with `variants.read_variant_manifest`; tests in
`tests/test_cip002f_runner_write_guard.py`.

- A variant run with no `--from`/`--only` starts at its first changed stage.
  Asking for an earlier (shared) stage is refused in `plan_run`, and again in
  `execute_run` for a plan built by hand.
- The opener allows reads from the primary root (linked stage files resolve
  there); outputs still resolve inside the variant folder, and each stage's
  output stores and row-record file are checked before taking the lock and
  again just before saving.
- Linked files are fingerprinted by size and modification time, not content
  hash, before the run and checked after each stage; a change fails the run.
- The variant builder refuses a variant that changes nothing, so the
  "no parameter changes" criterion is tested with a variant that changes a
  parameter no stage reads.
- The saving functions refusing links is the separate `save-refuses-links` task.

Status: Completed.
