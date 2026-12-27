---
id: "2026-12-27_cip0043-see-others-gate"
title: "Control when reviewers see each other's scores"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0043-resolve-field"
  - "2026-12-26_cip0039-edit-journal"
related_cips:
  - "0043"
---

# Task: Control when reviewers see each other's scores

## Description

Add `see_others` with `never` (the default), `after_own`, `after_all` and `always`, and
apply it on the server to every way of reading a value.

## Acceptance Criteria

- [ ] Each setting is tested before and after the gate opens, on every read path: pages, listings, filters, sorting, computes, downloads, errors, conflict messages, provenance and recovered edits
- [ ] An unsaved score never opens the gate and is never shown to others
- [ ] `after_own` or `after_all` with no `scored` field, or a shared one, is an error
- [ ] A gate note is in the journal before the reviewer is shown another's score
- [ ] An access rule can let a named person past the gate
- [ ] `after_own` and `after_all` are refused, with an explanation, until independent scores are kept

## Implementation Notes

The last criterion holds the release order in CIP-0043: an independent score lost before
then cannot be recovered. The independent-scores task removes the refusal.

`never` and `always` need no gate notes. The access rule needs CIP-0038 step 6, and can be
finished after the rest. Document that the gate does not protect the file itself.

## Related

- CIP: 0043 (step 3)
- Access rules: backlog `2026-12-26_cip0038-identity-access-attribution`

## Progress Updates

### 2026-12-27

Task created with Proposed status.
