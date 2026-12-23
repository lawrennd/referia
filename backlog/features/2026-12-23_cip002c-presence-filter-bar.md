---
id: "2026-12-23_cip002c-presence-filter-bar"
title: "Presence filter: filter-bar select, filter_defaults and documentation"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-23_cip002c-presence-filter-predicate"
related_cips:
  - "002C"
---

# Task: Presence filter: filter-bar select, `filter_defaults` and documentation

## Description

Render `type: presence` filters in `referia/web/render.py::render_filter_bar`
as an Any / Filled / Empty select with form field `filter__<field>`, matching
the boolean filter. Normalise `filled` / `empty` / `any` (case-insensitive) in
`resolve_filter_defaults`, falling back to `any` for unknown values. Add a
presence filter to `examples/overview_inline_list/_referia.yml`, which is where
the other filter types are shown.

## Acceptance Criteria

- [x] The select renders with the current state selected, and `label` is used when given.
- [x] `POST /filters` with `filter__<field>=empty` narrows the listing to empty rows.
- [x] `display.filter_defaults` accepts `filled`, `empty` and `any` in any case; other values give `any`.
- [x] The example config shows `type: presence` with `empty_values`.
- [x] Render and route tests pass alongside the existing filter tests.

## Implementation Notes

Migrating the `has_*` filters in `dods-pub-dialogue` `02_extract` belongs to
that study's repository, not this task. When it happens, check the counts
against the backfill: 5,785 units with no concerns and 8,127 with no benefits.

## Related

- CIP: 002C

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002C was accepted.

Implemented the Any / Filled / Empty select in `render_filter_bar`, form
parsing in `_parse_filter_form`, case-insensitive `filter_defaults`
normalisation (falling back to `any` on unknown values), and the `notes`
presence filter example in `examples/overview_inline_list/_referia.yml`. Full
suite: 1647 passed.
