---
id: "2026-12-26_cip0038-identity-access-attribution"
title: "Identify users, limit access and record who edited"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_cip0039-edit-journal"
  - "2026-12-26_cip0038-bind-guard-and-csrf"
  - "2026-12-26_cip0037-safe-store-writes"
  - "2026-12-27_cip0038-run-launched-by"
related_cips:
  - "0038"
---

# Task: Identify users, limit access and record who edited

## Description

Take identity from local configuration or a trusted proxy, apply per-config
access rules, and log each saved edit with its user.

## Acceptance Criteria

- [ ] An identity header from an untrusted address is ignored
- [ ] A user without a rule cannot list, open, edit or download from a config
- [ ] `/errors` needs an operator right
- [ ] Each saved human edit appears once in the attribution log
- [ ] Each stored value has a last edit: person or machine, and the user or launcher
- [ ] Values edited outside referia, and series stores, show as `unknown` or unconfirmed
- [ ] Saving another person's abandoned edit leaves them as its editor
- [ ] The review page and `referia provenance` show the last edit
- [ ] Assessment values are not logged by default

## Implementation Notes

Agree the trusted-proxy rules with lynguine CIP-0039, so the two servers behave
alike. Split this task when CIP-0038 is accepted.

## Related

- CIP: 0038 (steps 4 to 6)
- lynguine CIP-0039

## Progress Updates

### 2026-12-26

Task created with Proposed status.
