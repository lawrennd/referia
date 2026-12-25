---
id: "2026-12-25_cip002f-noop-rerun-marks-stale"
title: "Rerunning a finished variant marks it out of date"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-25"
category: "bugs"
related_cips: ["002F"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- variants
- freshness
---

# Task: Do not mark later stages stale when a rerun recomputes nothing

## Description

Recording a stage marks its owned descendants as needing a rerun, even when the
stage skipped every row because all were filled. Running a finished two-stage
variant a second time without `--refresh` therefore gives:

```
out_of_date  03_gather: 02_more reran in run-...
```

Nothing changed, but the only way back to `current` is `--refresh`, which
recomputes every row. For a prompt variant that is a new paid extraction.

## Acceptance Criteria

- [x] Rerunning a `current` variant with nothing to compute leaves it `current`.
- [x] A stage that recomputes at least one row still marks its owned descendants as needing a rerun.

## Related

- CIP: 002F ("Keeping variants current")
- Task: 2026-12-24_cip002f-out-of-date

## Progress Updates

### 2026-12-25

Task created. Found while testing 2026-12-25_cip002f-freshness-misses-inherited-stores.

Fixed. `record_stage_inputs` takes `recomputed`, and the runner passes whether
any row was computed. Tests are in `tests/test_cip002f_two_owned_stages.py`.
