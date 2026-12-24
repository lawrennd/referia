---
id: "2026-12-24_cip002f-out-of-date"
title: "Report variants whose shared inputs have changed"
category: "features"
status: "Ready"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip002f-runner-write-guard"
  - "2026-12-24_cip002f-variant-commands"
related_cips:
  - "002F"
---

# Task: Out-of-date variants

## Description

When a variant run finishes, record in `variant.yml` the sha256 of each linked
(shared) store and parameters file it read. Add
`variant_status(study_root, name) -> "current" | "out_of_date" | "not_run"`,
comparing the recorded hashes with the primary files now.

`referia variants list` shows the status and the changed files. `--all-variants`
reports out-of-date variants; a stale variant's results are not treated as
current until it is rerun (it is rerun from its first changed stage, or from the
earliest stage whose shared input changed if that is later).

## Acceptance Criteria

- [ ] Changing a primary store upstream of `03_cluster` marks `k60` and `k90` out of date.
- [ ] Changing a store downstream of a variant's first changed stage does not mark it out of date.
- [ ] Rerunning the variant returns it to `current`.

## Related

- CIP: 002F (Implementation Plan step 6; "Keeping variants current")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-002F was accepted.
