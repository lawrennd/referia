---
id: "2026-12-24_cip0030-provenance-command"
title: "referia provenance command and mixed-settings store status"
category: "features"
status: "Ready"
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

- [ ] `provenance` reads one records file per stage, however many runs filled the store.
- [ ] After changing the temperature and running one row, `provenance` reports both settings with their counts.
- [ ] Rows without records are reported as `unknown`, never inferred from current parameters.
- [ ] The stage's store status flags a column filled with more than one combination of settings.

## Related

- CIP: 0030 (Part 1, "Finding the origin of a value")
- Requirement: REQ-0011

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.
