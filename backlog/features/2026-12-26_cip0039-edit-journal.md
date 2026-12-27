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
  - "2026-12-26_cip0037-safe-store-writes"
related_cips:
  - "0039"
---

# Task: Journal edits so Save and Reload act on one session

## Description

Record each change on disk with its session, actor, old and new value, a unique id and
the change it replaced. Save writes one session's entries. Reload undoes one session's
entries. Unsaved entries are recovered after a restart.

## Acceptance Criteria

- [ ] Save writes only the asking session's edits
- [ ] Reload leaves other sessions' unsaved edits in place
- [ ] Timestamps and combinators are saved and undone with their edit
- [ ] The run-marker reload in `_save_with_run_guard` keeps unsaved edits
- [ ] Each entry carries its actor: person or machine, and the user or launcher
- [ ] An edit is on disk before it is acknowledged; if it cannot be written, it is refused
- [ ] Unsaved edits return after a restart, with their session and actor
- [ ] Edits whose session never returns are listed, so that they can be saved or discarded
- [ ] A store cell changed while the server was stopped becomes a conflict
- [ ] A save marker lists the changes saved and the user who saved them
- [ ] A server stopped during a Save reports no false conflict when it restarts, and that marker has no user
- [ ] A gate note can be recorded, with row, reviewer and time
- [ ] An incomplete last line is ignored and logged; damage elsewhere is an error
- [ ] A second server on the same study refuses to start editing
- [ ] Compaction drops saved values, and keeps unsaved entries, gate notes and the save markers CIP-0043 needs
- [ ] The journal is readable only by its owner and ignored by git
- [ ] `save_flows()` without a session still saves everything

## Implementation Notes

`store_merge.py` already re-applies selected cells to a fresh load. The journal
replaces the whole-frame diff as the source of those cells. Series stores keep
whole-store merging, and the page says that their unsaved edits are lost on restart.

Capture changes in `set_cell`, from lynguine CIP-0040 (its backlog
`2026-12-26_cip0040-explicit-cell-access`). Recording gate notes belongs here; deciding
when a gate opens belongs to CIP-0043.

## Related

- CIP: 0039 (steps 3, 4 and 6)

## Progress Updates

### 2026-12-26

Task created with Proposed status.

### 2026-12-27

Added recovery, save marker and gate note criteria from the accepted CIP-0039.
