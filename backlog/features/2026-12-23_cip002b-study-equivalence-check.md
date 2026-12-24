---
id: "2026-12-23_cip002b-study-equivalence-check"
title: "Enable concurrency in dods-pub-dialogue 02_extract and check serial/concurrent equivalence"
status: "Completed"
priority: "Medium"
category: "features"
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

- [x] Concurrent and serial runs produce the same extractions for the slice (any differences explained by provider nondeterminism).
- [x] Batch wall-clock time is recorded for both runs.
- [x] No 429 storm: retries with backoff absorb rate limiting at the chosen concurrency.

## Implementation Notes

dods-pub-dialogue has unrelated uncommitted and untracked files; touch only
`02_extract.md` and add it surgically.

## Related

- CIP: 002B

## Progress Updates

### 2026-12-23

Task created with Proposed status; ready once the batch runner lands.

Set `batch: 50` and `concurrency: 8` on the four extract `PopulateButton`s in
`dods-pub-dialogue/02_extract.md` (dods-pub-dialogue 0add14a). Checked on a
copy of the study with a headless harness: the concern pass over the first 200
units, temperature 0, serial `run_populate` loop versus `run_populate_batch` in
four batches of 50.

| Run | Wall clock | Per 10 units | Failures | OpenAI retries |
|-----|-----------:|-------------:|---------:|---------------:|
| Serial | 181.3 s | 9.1 s | 0 | 0 |
| `concurrency: 8` | 25.5 s (batches 7.7 / 5.9 / 5.8 / 6.1 s) | 1.3 s | 0 | 0 |

Speed-up 7.1x. Serial and concurrent payloads differed on 21 of 200 units; a
control of two serial runs differed on 22 of 200, so the differences are
provider nondeterminism at temperature 0, not concurrency. Differing units
are paraphrases of the same unit's concerns (often sharing most phrases), with
no sign of misplaced rows. No 429s at concurrency 8.

`02_extract.md` previously passed no `temperature`, so live runs used
`llm_extract_phrases`' default of 0.2 rather than the write-up's 0; it now sets
`temperature: 0` (dods-pub-dialogue 5f2cc24).
