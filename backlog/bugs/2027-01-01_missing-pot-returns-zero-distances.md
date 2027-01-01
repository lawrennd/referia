---
id: "2027-01-01_missing-pot-returns-zero-distances"
title: "Document distances are zero when POT is missing"
category: "bugs"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0016"
  - "0028"
---

# Task: Document distances are zero when POT is missing

## Description

`run_document_distance_analysis` needs POT (`referia[distance]`). Without it,
`emd_distance_matrix` raises an error that says how to install it, as CIP-0016 asks. But
`run_document_distance_analysis` catches that error and returns a matrix of zeros, with only
a note in its Markdown output. Saving that result replaces good distances.

There are two copies of the function:

| Copy | Used by | State |
|---|---|---|
| `vongole.functions.distance` | Review pages and `referia run` (CIP-0028) | Fixed in vongole PR 68. `uv.lock` holds an earlier vongole, so referia still gets zeros |
| `referia.assess.compute.distance` | Direct Python calls, and `Compute._run_document_distance_analysis` | Same fault |

Two tests expect the zeros or the note. CI does not install POT, so no test there checks a
real distance.

## Acceptance Criteria

- [x] Without POT, referia's copy raises the existing error and returns nothing
- [x] Tests cover the missing package, whether or not POT is installed
- [x] The note about missing group labels is still tested
- [ ] `uv.lock` holds a vongole that includes PR 68, and a test checks that the function a
      page uses raises
- [ ] CI installs the `distance` extra, and a test checks a real distance

## Related

- CIP: 0016, 0028
- vongole backlog: `2026-12-31_missing-pot-returns-zero-distances`

## Progress Updates

### 2027-01-01

Task created. referia's copy fixed on branch `distance-missing-pot-error`. The last two
criteria are still to do.
