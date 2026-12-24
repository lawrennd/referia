---
id: "2026-12-24_cip002f-runner-write-guard"
title: "Runner protects shared stores when running a variant"
category: "features"
status: "Ready"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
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

- [ ] Running a variant from a stage before its first changed stage raises `PipelineRunError`.
- [ ] A stage whose output resolves to a linked primary store is refused before writing.
- [ ] Two variants run on a synthetic study leave every primary file byte-identical.
- [ ] A variant's `run.yml` names its primary root; its snapshot contains only owned stores.
- [ ] A variant with no parameter changes gives the same results as the primary run.

## Related

- CIP: 002F (Implementation Plan step 3; "Protecting shared stores"; "Run records and snapshots")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.
