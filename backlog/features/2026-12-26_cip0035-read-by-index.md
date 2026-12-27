---
id: "2026-12-26_cip0035-read-by-index"
title: "Render panels and listings by index, without moving the cursor"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_web-writes-use-shared-cursor"
related_cips:
  - "0035"
---

# Task: Render panels and listings by index, without moving the cursor

## Description

Give `WebReviewer` index-taking forms of the reads the web routes use, and use
them for panels, listings and record documents (CIP-0035, Phase 2).

## Acceptance Criteria

- [ ] Panel, listing and document routes do not call `set_index()`
- [ ] `GET /record` without an index redirects to the first record in the working set
- [ ] Listing or viewing records adds no series rows, and listing runs no pre- or post-computes
- [ ] A panel refresh in one tab is unaffected by navigation in another

## Implementation Notes

`_collect_listing_entries` sets the index for every row and restores it, which
runs referia's compute hooks each time. Measure listing time before and after.

`focused(index)` can serve as an interim helper, provided nothing awaits inside
it.

## Related

- CIP: 0035 (Phase 2)

## Progress Updates

### 2026-12-26

Task created with Proposed status.
