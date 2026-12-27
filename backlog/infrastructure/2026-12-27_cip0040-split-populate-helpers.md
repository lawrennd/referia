---
id: "2026-12-27_cip0040-split-populate-helpers"
title: "Move populate helpers out of routes.py"
category: "infrastructure"
status: "Proposed"
priority: "Medium"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0040-split-reviewer-cache"
related_cips:
  - "0040"
---

# Task: Move populate helpers out of routes.py

## Description

Create `web/populate.py` for button lookup, counts, progress, status HTML and run
and row records (CIP-0040, step 4).

## Acceptance Criteria

- [ ] The move check passes
- [ ] Existing imports from `referia.web.routes` still work
- [ ] Patch targets in the tests point at the new module
- [ ] The new module does not import `referia.web.routes`
- [ ] The full test suite passes
- [ ] `_run_populate_and_respond` and `_run_populate_all_and_respond` stay in `routes.py`

## Implementation Notes

The two responders depend on panel and out-of-band rendering in `routes.py`. Moving
them would create an import cycle, and CIP-0037 changes them.

The row-record tests patch `_page_run_target` on the routes module. Its callers
move, so those patches would have no effect unless they are updated.

## Related

- CIP: 0040 (step 4)
- Prepares for CIP-0037

## Progress Updates

### 2026-12-27

Task created with Proposed status.
