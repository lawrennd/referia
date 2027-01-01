---
id: "2027-01-01_missing-pot-returns-zero-distances"
title: "Document distances are zero when POT is missing"
category: "bugs"
status: "Completed"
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
| `vongole.functions.distance` | Review pages and `referia run` (CIP-0028) | Fixed in vongole PR 68, but `uv.lock` held an earlier vongole, so referia still got zeros |
| `referia.assess.compute.distance` | Direct Python calls, and `Compute._run_document_distance_analysis` | Same fault |

Two tests expected the zeros or the note. CI did not install POT, so no test there checked a
real distance.

## Acceptance Criteria

- [x] Without POT, referia's copy raises the existing error and returns nothing
- [x] Tests cover the missing package, whether or not POT is installed
- [x] The note about missing group labels is still tested
- [x] `uv.lock` holds a vongole that includes PR 68, and a test checks that the function a
      page uses raises
- [x] CI installs the `distance` extra, and a test checks a real distance

## Related

- CIP: 0016, 0028
- vongole backlog: `2026-12-31_missing-pot-returns-zero-distances`

## Progress Updates

### 2027-01-01

Task created. Fixed on branch `distance-missing-pot-error`: referia's copy raises, `uv.lock`
holds vongole `89a5b47` (which also brings in vongole PR 67), and every CI job that runs the
tests installs POT.

A study with its own installation needs its vongole updated separately.
