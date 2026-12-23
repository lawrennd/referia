---
id: "2026-12-23_cip002b-study-equivalence-check"
title: "Enable concurrency in dods-pub-dialogue 02_extract and check serial/concurrent equivalence"
status: "Proposed"
priority: "Medium"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-23_cip002b-run-populate-batch"
related_cips:
  - "002B"
---

# Task: Enable concurrency in dods-pub-dialogue 02_extract and check serial/concurrent equivalence

## Description

Set `batch` and `concurrency` on the extract `PopulateButton`s in
`dods-pub-dialogue/02_extract.md`, choosing `concurrency` to fit the
provider's tokens-per-minute tier (about 600 input tokens per call). Run a
200-unit slice serially and with `concurrency: 8` at temperature 0 and compare
`extracts.parquet` row for row. Record the batch wall-clock time against the
~12.5 s serial baseline for 10 units.

## Acceptance Criteria

- [ ] Concurrent and serial runs produce the same extractions for the slice (any differences explained by provider nondeterminism).
- [ ] Batch wall-clock time is recorded for both runs.
- [ ] No 429 storm: retries with backoff absorb rate limiting at the chosen concurrency.

## Implementation Notes

dods-pub-dialogue has unrelated uncommitted and untracked files; touch only
`02_extract.md` and add it surgically.

## Related

- CIP: 002B

## Progress Updates

### 2026-12-23

Task created with Proposed status; ready once the batch runner lands.
