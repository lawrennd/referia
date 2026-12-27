---
id: "2026-12-27_cip0043-unsaved-score-ownership"
title: "Let only the reviewer or a moderator act on unsaved scores"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-resolve-field"
  - "2026-12-27_cip0043-see-others-gate"
  - "2026-12-26_cip0039-session-store"
  - "2026-12-26_cip0039-edit-journal"
  - "2026-12-26_cip0038-identity-access-attribution"
related_cips:
  - "0043"
---

# Task: Let only the reviewer or a moderator act on unsaved scores

## Description

Tie unsaved per-reviewer scores to the user as well as the session, and limit who can
save or discard abandoned ones.

## Acceptance Criteria

- [ ] Two reviewers use one browser in turn: the second neither sees nor saves the first's unsaved scores, and the first gets them back
- [ ] When a session has gone, its scores are offered to the same user in their next one
- [ ] Another reviewer cannot save or discard an abandoned score, and is not told whose it is or its value
- [ ] A moderator can save or discard it, and the reviewer remains its editor
- [ ] The gate stays shut after a moderator's save until the reviewer saves, changed or not
- [ ] A save marker with no user, left by a crash, is treated like a moderator's
- [ ] An unsaved machine score belongs to whoever launched the compute
- [ ] Abandoned edits to shared fields can still be saved by anyone

## Implementation Notes

The save marker names the user who saved, who can differ from the `actor` of the change.
Moderators come from the CIP-0038 access rules.

## Related

- CIP: 0043 (step 5)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
