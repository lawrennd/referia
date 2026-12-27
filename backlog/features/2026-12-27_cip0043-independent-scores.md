---
id: "2026-12-27_cip0043-independent-scores"
title: "Keep the score given before the gate opened"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-see-others-gate"
  - "2026-12-26_cip0039-edit-journal"
related_cips:
  - "0043"
---

# Task: Keep the score given before the gate opened

## Description

When a reviewer saves a changed score with the gate open to them, keep the earlier score
in `<column>_independent` and the time in `<column>_revised`.

## Acceptance Criteria

- [ ] With `after_own`, a reviewer saves 7, sees the others and saves 5: the score is 5, `_independent` is 7 and `_revised` has the time
- [ ] A later change to 6 alters only the score
- [ ] A score first given after the gate opened has a `_revised` time and an empty `_independent`
- [ ] A score typed before the gate opened and saved after it is a revision
- [ ] With `after_all`, one reviewer clears a score after the gate opened, and another's change is still a revision, also after a restart and compaction
- [ ] A reviewer let past the gate by an access rule is treated as if it were always open
- [ ] Other reviewers see `_independent` only through the gate
- [ ] `never` and `always` do not add the columns
- [ ] `after_own` and `after_all` are no longer refused

## Implementation Notes

Decide at Save, not when the value is typed. Write both columns in the same Save as the
change, with its `edit_id`. Whether the gate has opened comes from the gate notes in the
CIP-0039 journal, which compaction keeps.

## Related

- CIP: 0043 (step 4)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
