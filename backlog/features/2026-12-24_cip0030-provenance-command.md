---
id: "2026-12-24_cip0030-provenance-command"
title: "referia provenance command and mixed-settings store status"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0030-row-records"
related_cips:
  - "0030"
---

# Task: `referia provenance` and mixed-settings store status

## Description

Add `referia provenance --root . STAGE [--index UNIT] [--field FIELD]`. It
prints the latest record for one value, or a count for each combination of
settings in a column. Rows made before run records are counted as `unknown`.

Show mixed settings within one column in the stage's store status (REQ-0011).

## Acceptance Criteria

- [x] `provenance` reads one records file per stage, however many runs filled the store.
- [x] After changing the temperature and running one row, `provenance` reports both settings with their counts.
- [x] Rows without records are reported as `unknown`, never inferred from current parameters.
- [x] The stage's store status flags a column filled with more than one combination of settings.

## Related

- CIP: 0030 (Part 1, "Finding the origin of a value")
- Requirement: REQ-0011

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.

### 2026-12-24

Completed. `referia/assess/provenance.py` groups a stage's records by function,
version, model version, prompt hash and settings. Settings read from the data
differ by row, so records now name them in `data_args` and grouping leaves them
out; for older records, a setting that varies within one run is treated the
same way. Rows the output store holds without a record count as `unknown`.
`--format json` gives the same counts for scripts. The `mixed_settings` store
status entry is added both by referia's `named_store_status` and by the web
reviewer, since served pages may use vongole's copy of that compute.
