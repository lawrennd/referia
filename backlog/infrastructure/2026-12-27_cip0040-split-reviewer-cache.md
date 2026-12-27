---
id: "2026-12-27_cip0040-split-reviewer-cache"
title: "Move the reviewer cache and shared web helpers out of routes.py"
category: "infrastructure"
status: "Proposed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-26_web-writes-use-shared-cursor"
  - "2026-12-27_cip0040-move-check"
related_cips:
  - "0040"
---

# Task: Move the reviewer cache and shared web helpers out of routes.py

## Description

Create `web/responses.py` for shared error and escaping helpers, and
`web/reviewers.py` for config resolution, the reviewer cache and the study-root
helpers (CIP-0040, step 2).

## Acceptance Criteria

- [ ] The move check passes
- [ ] Existing imports from `referia.web.routes` still work
- [ ] Patch targets in the tests point at the new module
- [ ] The new module does not import `referia.web.routes`
- [ ] The full test suite passes
- [ ] `run_routes.py` imports these helpers from the new modules

## Implementation Notes

`_REVIEWER_BUILD_LOCK` must exist once. Import it, and do not define a second one.

`tests/test_cip0030_run_summary.py` and `tests/test_cip0030_row_records.py` patch
`_candidate_study_roots` and `_reviewer_config_file` on the routes module. Some
callers stay in `routes.py` and some move later, so check which module each patched
call goes through.

## Related

- CIP: 0040 (step 2)
- Prepares for CIP-0039

## Progress Updates

### 2026-12-27

Task created with Proposed status.
