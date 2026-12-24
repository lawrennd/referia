---
id: "2026-12-24_dry-run-lists-checks"
title: "List each stage's checks in referia run --dry-run"
category: "features"
status: "Proposed"
priority: "Low"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0030"
---

# Task: List each stage's checks in `referia run --dry-run`

## Description

`referia run --dry-run` reports stages, buttons and row counts, but not the
checks a stage will run. A dry run is where a user decides whether to pay for
LLM calls, so it should show which checks will stop the run, and ideally
their current values against the saved stores.

Found while confirming the dods-pub-dialogue study checks: the dry run
planned without error but gave no sign the checks existed.

Two related things seen in the same session:

- A run record that cannot be written only logs a warning (to
  `lynguine.log`), so the CLI reported results while `run.yml` stayed at
  `state: running`. The CLI could say when the record was not written.
- In that study, 02_embed's rows are not counted under the restricted
  compute profile (`check_embed_out_of_date` is not admitted).

## Acceptance Criteria

- [ ] Text and JSON dry-run output list each run stage's checks with measure, limits and `on_fail`.
- [ ] Optionally, the current value of each check against saved stores, marked as a preview.
- [ ] Tests cover both formats.

## Related

- CIP: 0030 (Part 3)

## Progress Updates

### 2026-12-24

Task created with Proposed status.
