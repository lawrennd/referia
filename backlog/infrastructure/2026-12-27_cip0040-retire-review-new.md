---
id: "2026-12-27_cip0040-retire-review-new"
title: "Decide whether to remove review_new.py"
category: "infrastructure"
status: "Completed"
priority: "Low"
created: "2026-12-27"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
github_issue: ""
github_prs: [237]
dependencies: []
related_cips:
  - "0040"
---

# Task: Decide whether to remove review_new.py

## Description

`referia/assess/review_new.py` is a 1,260-line parallel copy of `Reviewer`.
CIP-0013 kept it for the time being and named it a candidate for folding or
deleting later. No module in the package imports it.

## Acceptance Criteria

- [x] The decision and reason are recorded in CIP-0040
- [x] If removed, any behaviour worth keeping is in `review.py` first
- [x] If removed, `tests/test_create_viewer_dispatch.py` covers `review.py` only
- [x] If kept, the module says what it is for (not kept)

## Implementation Notes

Compare it with `review.py` before deciding. Check local notebooks and other
repositories for imports, which a search of this one cannot find.

## Related

- CIP: 0040 (step 6)
- CIP: 0013
- Backlog: `2026-10-19_cip0013-phase-d-review-new-triage`

## Progress Updates

### 2026-12-27

Task created with Proposed status.

### 2027-01-01

Removed, with its two tests. A search of the local checkouts and notebooks found no other
import. The equivalent tests for `review.py` remain. Merged in PR 237.
