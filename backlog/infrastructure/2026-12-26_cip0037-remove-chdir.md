---
id: "2026-12-26_cip0037-remove-chdir"
title: "Remove process-wide directory changes from WebReviewer"
category: "infrastructure"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0037"
---

# Task: Remove process-wide directory changes from WebReviewer

## Description

`web_review.py` calls `os.chdir(self._directory)` in 12 places. This is safe only
while handlers never overlap. Resolve paths against the review directory instead.

## Acceptance Criteria

- [ ] `web_review.py` contains no `os.chdir`
- [ ] The working directory is the same before, during and after every route
- [ ] Computes that depended on the working directory are listed, with what replaced it
- [ ] Studies using `../info` style paths still load and save

## Implementation Notes

Can start at any time. CIP-0033 is the precedent for the LLM cache path. lynguine
may need changes where it resolves relative paths without `base_directory`.

## Related

- CIP: 0037 (step 1)

## Progress Updates

### 2026-12-26

Task created with Proposed status.
