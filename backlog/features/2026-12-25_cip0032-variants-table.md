---
id: "2026-12-25_cip0032-variants-table"
title: "Variants table on the web study page"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-25"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-25_cip0032-primary-only-stages"
related_cips:
  - "0032"
---

# Task: Variants table on the web study page

## Description

Show each declared variant's name, freshness status, rerun-from stage and
last run on a `/variants` page of the served study (linked from its root listing)
(CIP-0032). It reads `variant_statuses(study_root)`.

## Acceptance Criteria

- [x] The study page lists variants when the study declares any, and omits the section otherwise.
- [x] Out-of-date and not-run variants are visibly distinct from current ones.
- [x] A test renders the study page for a study with a built, an out-of-date and a not-run variant.

## Related

- CIP: 0032

## Progress Updates

### 2026-12-25
Created. The `variant_statuses` precompute originally planned for this CIP was dropped (see the CIP amendment): study code calls the Python API.

### 2026-12-25
Implemented and tested.
