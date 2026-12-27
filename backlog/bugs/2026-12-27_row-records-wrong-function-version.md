---
id: "2026-12-27_row-records-wrong-function-version"
title: "Row records store the implementation version, which is never bumped"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0030", "002E"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- provenance
- vongole
---

# Task: Record the declared function version

## Description

`function_version` reads `entry.primary().version`. Vongole components are
versioned by bumping `Spec.version`; `Implementation.version` is never set, so
every admitted function is recorded as version `1`. The two differ for 13 of 59
components, including `llm_extract_phrases` and `subject_vq_fit`.

Study candidates in `_compute/` are not in the admitted registry, so they are
recorded as `unknown`.

CIP-002E uses the version to decide what to skip, so this comes first.

## Acceptance Criteria

- [x] Admitted functions are recorded with `Spec.version`
- [x] Candidates are recorded with the `Spec.version` they declare
- [x] A function with no declared version is still `unknown`
- [x] The vongole change that puts `version` on registry entries is merged

## Implementation Notes

Vongole adds `version` to admitted and candidate registry entries. The plan
carries it to the record. With an older vongole, admitted functions fall back to
the registry's `Spec.version` and candidates stay `unknown`.

Existing records are not rewritten. A `1` made before this fix says nothing
about the version used.

## Related

- CIP: 0030, 002E

## Progress Updates

### 2026-12-27

Task created. Fix drafted with tests in `tests/test_cip0030_row_records.py`.

Completed. Merged as vongole PR 51 and referia PR 183, which also moves the
vongole pin in `uv.lock`.
