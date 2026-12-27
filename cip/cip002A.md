---
id: "002A"
title: "Development Compute Profile, Candidate Paths, and Unadmitted-Compute Banner"
status: "Implemented"
created: "2026-12-20"
last_updated: "2026-12-20"
author: "Neil Lawrence"
compressed: false
related_requirements:
  - "001B"
  - "000B"
  - "0011"
related_cips:
  - "0028"
  - "0029"
tags:
  - compute
  - vongole
  - security
  - web
---

# CIP-002A: Development Compute Profile, Candidate Paths, and Unadmitted-Compute Banner

## Status

- [x] Proposed
- [x] Accepted
- [x] In Progress
- [x] Implemented
- [ ] Closed

## Summary

Wire `vongole` REQ-0005 / CIP-000A (`compute_profile="development"` and confined
`--candidate-path`) into `referia serve`, `referia.assess.compute.Compute`,
`referia.assess.data.CustomDataFrame`, `WebReviewer`, `named_store_status`, and
the web review panel banner.

## Motivation

Application projects such as `dods-pub-dialogue` author domain-specific
`@candidate` compute functions in `_compute/` while interactive pipeline stages
(`03_cluster`, `04_grain`, …) are iterated in the browser via `PopulateButton`s
before promotion into `vongole`. Without explicit operator opt-in at server
startup, pages either cannot invoke staged candidates at all or would have to
weaken `restricted` governance globally.

## Detailed Description

1. **Operator CLI opt-in (`referia serve`)**:
   - `--compute-profile {restricted,unrestricted,development}` (default `None` → `restricted`).
   - `--candidate-path PATH` (repeatable; requires `--compute-profile development`).
     Under `development`, defaults to `_compute` in the project root when that
     folder exists; an explicit path replaces the default.
   - `create_app` validates confinement of `candidate_paths` inside the serve root
     (or single-config directory) at startup via `vongole.candidates.load_candidate_paths`.
2. **Non-escalation from page YAML**:
   - `referia.assess.compute.Compute.__init__` and `WebReviewer` refuse any page or
     interface configuration that sets `compute_profile: development` or
     `candidate_paths`, raising `ValueError` (rendered as HTTP 503 on web routes).
3. **Engine & reload forwarding**:
   - `referia.assess.data.CustomDataFrame.from_flow` / `compute_from_flow` and
     `WebReviewer.__init__` / `_load_data` forward operator `compute_profile`,
     `candidate_paths`, and `project_root`.
4. **Visible unadmitted-compute banner & store status**:
   - `WebReviewer.candidates_used()` exposes candidate names invoked on the page.
   - `review_panel.html` includes `#candidate-compute-banner`, populated on initial
     render and swapped via HTMX OOB after `PopulateButton` execution whenever one
     or more candidates have run (`"Unadmitted compute used: …"`).
   - `named_store_status` includes a `candidates_used` entry when non-empty.

## Implementation Plan

1. Update `referia/assess/compute/stores.py`, `referia/assess/compute/__init__.py`, and `referia/assess/data.py`.
2. Update `referia/assess/web_review.py` to enforce page non-escalation, forward operator profile/paths on boot and reload, and expose `candidates_used()`.
3. Update `referia/cli.py`, `referia/web/app.py`, `referia/web/routes.py`, `referia/web/templates/review_panel.html`, and `referia/web/static/style.css`.
4. Add unit and FastAPI route tests in `tests/test_cip002a_candidate_profile.py`.

## Backward Compatibility

Default `referia serve` without `--compute-profile` remains `restricted`; existing
admitted pages behave identically and render an empty `#candidate-compute-banner`.

## Testing Strategy

- CLI parser & startup validation (`--candidate-path` without `--compute-profile development`, path traversal outside root).
- Page-level `compute_profile: development` and `candidate_paths:` refused with `ValueError` / HTTP 503 even when the server runs in `development` mode.
- `PopulateButton` invoking a `@candidate` under `--compute-profile development --candidate-path _compute` succeeds, records `candidates_used()`, and renders the `"Unadmitted compute used:"` banner (initial and HTMX OOB).

## Related Requirements

- REQ-001B (`req001B_yaml-compute-vongole-restricted-sole.md`)
- REQ-000B (`req000B_secure-web-and-ci-surface.md`)
- REQ-0011 (`req0011_named-store-status.md`)

## Implementation Status

- [x] Design CLI, non-escalation, and banner contract
- [x] Implement engine, `WebReviewer`, CLI, and web banner wiring
- [x] Add `tests/test_cip002a_candidate_profile.py`

## References

- `vongole` REQ-0005 and CIP-000A (`vongole/candidates.py`)
- `lynguine` CIP-0025 (`lynguine/assess/compute.py`, `lynguine/assess/select.py`)
