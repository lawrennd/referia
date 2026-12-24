---
id: "2026-12-23_cip002d-referia-run-cli"
title: "referia run CLI and end-to-end stage execution engine"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-23_cip002d-inherit-pipeline-discovery"
  - "2026-12-23_cip002d-shared-populate-runner"
  - "2026-12-23_cip002d-execute-key-and-check"
  - "2026-12-23_cip002d-run-lock-and-cache-marker"
related_cips:
  - "002D"
---

# Task: `referia run` CLI and end-to-end stage execution engine

## Description

Implement the pipeline execution engine in `referia/assess/runner.py` and expose
it as `referia run` in `referia/cli.py`:

```
referia run --root . --to STAGE [--from STAGE] [--only STAGE]
            [--dry-run] [--refresh] [--allow-partial] [--yes]
            [--compute-profile development --candidate-path _compute]
```

Open each selected stage fresh from disk in topological order, run its declared
`execute` buttons across all rows, flush after each batch, save, advance the
run marker, and stop on row failure unless `--allow-partial` is set.

## Acceptance Criteria

- [x] Stages without `execute` in the active range are opened, saved, and reported as having no computes to run.
- [x] `--from STAGE` verifies that every ancestor stage already has saved output on disk before running any compute, stopping with a clear list of missing stages if not; `--only STAGE` behaves as `--from STAGE --to STAGE`; `--to STAGE` without `--from` starts at the first stage with `execute`.
- [x] `--dry-run` prints ordered stages, `execute` computes, row counts (including `refresh_if`-ticked rows), external-call counts, and any missing ancestor outputs without modifying stores.
- [x] Runs that would make external calls prompt for confirmation unless `--yes` is passed (and fail cleanly when stdin is non-interactive without `--yes`).
- [x] A failing row saves the current stage and stops the run cleanly unless `--allow-partial` is given, in which case remaining stages run and all failures are summarised with a non-zero exit code.
- [ ] End-to-end test on a multi-stage synthetic study with stub LLM/embedding computes produces stores identical to running each stage's buttons manually.

## Implementation Notes

Work in a worktree. Ensure `--compute-profile` and `--candidate-path` thread
through to `WebReviewer` exactly as `referia serve` does (CIP-002A).

## Related

- CIP: 002D
- CIP: 002A

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

### 2026-12-24

Completed in [#134](https://github.com/lawrennd/referia/pull/134), with `args.grain: corpus` and table release between planning and execution following in [#135](https://github.com/lawrennd/referia/pull/135). `tests/test_cip002d_pipeline_run.py` covers stage selection, missing ancestors, dry-run output, confirmation, `--allow-partial` and the lock.

The last criterion is not met: `test_cli_end_to_end` checks that a synthetic study completes, but does not compare its stores with those from pressing each button by hand. That comparison belongs with `2026-12-23_cip002b-study-equivalence-check`.
