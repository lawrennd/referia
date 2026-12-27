---
id: "2026-12-26_cip0039-stale-edit-check"
title: "Warn when an edit would overwrite a newer value"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_cip0039-edit-journal"
related_cips:
  - "0039"
---

# Task: Warn when an edit would overwrite a newer value

## Description

Send each cell's head (its latest `change_id`) with the page and back with the edit. If the cell has
changed since, show the current value and let the reviewer choose.

## Acceptance Criteria

- [ ] A stale edit writes nothing and shows the current value
- [ ] The reviewer can keep the current value or replace it
- [ ] A page from before a server restart can edit an unchanged cell, and is told if the cell has changed
- [ ] A cell with no changes yet is checked by a digest of its value, which is not written to the journal
- [ ] Replacing the current value records the current head in `replaces`
- [ ] Consecutive edits to one field from one page do not conflict with each other

## Implementation Notes

Each field response must return the new head, or a second edit from the same
page will look stale. Heads change for derived cells too, so out-of-band
widget refreshes must carry them.

## Related

- CIP: 0039 (step 5)

## Progress Updates

### 2026-12-26

Task created with Proposed status.

### 2026-12-27

Added criteria for cells with no changes yet and for `replaces`.
