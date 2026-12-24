---
id: "2026-12-20_cip002a-development-candidate-profile"
title: "Wire development candidate compute profile and banner into referia serve"
status: "Completed"
priority: "High"
category: "features"
created: "2026-12-20"
last_updated: "2026-12-20"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002A"
---

# Task: Wire development candidate compute profile and banner into referia serve

## Description

Expose `--compute-profile` and `--candidate-path` on `referia serve`, enforce
non-escalation from page YAML (`compute_profile: development` and
`candidate_paths`), forward operator candidate settings through `WebReviewer`
and `CustomDataFrame.from_flow`, and surface `"Unadmitted compute used: …"` in
both `#candidate-compute-banner` (initial + HTMX OOB) and `named_store_status`.

## Acceptance Criteria

- [x] `referia serve --compute-profile development --candidate-path _compute` loads confined `@candidate` modules at startup and makes them callable from `PopulateButton`s.
- [x] `--candidate-path` without `--compute-profile development` or outside the serve root fails fast.
- [x] Page YAML setting `compute_profile: development` or `candidate_paths` is refused with `ValueError` / HTTP 503.
- [x] Pages that invoke candidate functions display `"Unadmitted compute used: <names>"` in `#candidate-compute-banner` and record `candidates_used` in `named_store_status`.
- [x] Automated tests pass in `tests/test_cip002a_candidate_profile.py`.

## Implementation Notes

Preserve unrelated working-tree changes in `referia/assess/web_review.py`,
`referia/web/render.py`, `referia/web/routes.py`, and `tests/test_web_render.py`.

## Related

- CIP: 002A

## Progress Updates

### 2026-12-20
Created task in `In Progress` status following user approval of CIP-000A + referia CLI wiring.
