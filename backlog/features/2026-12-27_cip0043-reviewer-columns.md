---
id: "2026-12-27_cip0043-reviewer-columns"
title: "Expand per-reviewer fields into one column per reviewer"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0043"
---

# Task: Expand per-reviewer fields into one column per reviewer

## Description

Read `reviewers` and `per_reviewer` from the config, and give each per-reviewer
field one column per reviewer, with its timestamps.

## Acceptance Criteria

- [ ] `per_reviewer` can be set for a field, or for the whole config with a field turning it off
- [ ] Each reviewer's column gets `_modified` and `_created` columns by the existing rule
- [ ] The columns survive a round trip through Excel, CSV and YAML
- [ ] A name that collides with another column is an error when the config loads
- [ ] Removing a reviewer from the list keeps their saved columns
- [ ] Making an existing field per-reviewer reports the old column, and assigns its scores to nobody
- [ ] `referia check` reports a shared field that depends on a per-reviewer one, unless the gate is `always`
- [ ] Configs without `per_reviewer` do not change

## Implementation Notes

Can start at any time. `Interface` in `referia/config/interface.py` adds the timestamp
columns at load; add the reviewer columns just before that.

## Related

- CIP: 0043 (step 1)

## Progress Updates

### 2026-12-27

Task created with Proposed status.
