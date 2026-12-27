---
id: "2026-12-26_cip0039-edit-journal"
title: "Journal edits so Save and Reload act on one session"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_cip0039-session-store"
related_cips:
  - "0039"
---

# Task: Journal edits so Save and Reload act on one session

## Description

Record each edit with its session, old and new value and version. Save writes one
session's entries. Reload undoes one session's entries.

## Acceptance Criteria

- [ ] Save writes only the asking session's edits
- [ ] Reload leaves other sessions' unsaved edits in place
- [ ] Timestamps and combinators are saved and undone with their edit
- [ ] The run-marker reload in `_save_with_run_guard` keeps unsaved edits
- [ ] Each entry carries its actor: person or machine, and the user or launcher
- [ ] `save_flows()` without a session still saves everything

## Implementation Notes

`store_merge.py` already re-applies selected cells to a fresh load. The journal
replaces the whole-frame diff as the source of those cells. Series stores keep
whole-store merging.

## Related

- CIP: 0039 (steps 3 and 4)

## Progress Updates

### 2026-12-26

Task created with Proposed status.
