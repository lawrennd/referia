---
id: "2026-12-26_cip0039-session-store"
title: "Keep filters, sort and paging per browser session"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_cip0039-review-model-decision"
  - "2026-12-26_cip0035-read-by-index"
related_cips:
  - "0039"
---

# Task: Keep filters, sort and paging per browser session

## Description

Add a session store keyed by an opaque cookie, and move `_filter_state` and
`_list_query` from `WebReviewer` into it.

## Acceptance Criteria

- [ ] Two sessions keep different filters and pages on one config
- [ ] The cookie is random, `HttpOnly` and `SameSite=Lax`
- [ ] Idle sessions expire; one with unsaved edits does not expire silently
- [ ] Bulk edit and populate-all use the filters of the session that asked

## Implementation Notes

Bulk edit and populate-all act on the filtered working set. Until this is done,
another user changing a filter changes which rows they touch.

## Related

- CIP: 0039 (step 2)

## Progress Updates

### 2026-12-26

Task created with Proposed status.
