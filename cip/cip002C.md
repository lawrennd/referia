---
author: "Neil Lawrence"
created: "2026-12-23"
id: "002C"
last_updated: "2026-12-23"
status: "Implemented"
compressed: false
related_requirements:
  - "0017"
related_cips:
  - "0010"
  - "001C"
tags:
- cip
- web
- inline_list
- filters
title: "Presence filter: show rows where a field is filled or empty"
---

# CIP-002C: Presence filter: show rows where a field is filled or empty

## Status

- [x] Proposed - Initial idea documented
- [x] Accepted - Approved, ready to start work (2026-12-23)
- [x] In Progress - Actively being implemented (2026-12-23)
- [x] Implemented - Work complete, awaiting verification (2026-12-23)
- [ ] Closed - Verified and complete
- [ ] Rejected - Will not be implemented (add reason, use superseded_by if replaced)
- [ ] Deferred - Postponed (use blocked_by field to indicate blocker)

## Summary

Add a `type: presence` entry to `filters:`. It renders an Any / Filled /
Empty select and keeps rows whose field is, or is not, empty. Empty covers
missing values, blank strings and zero-length lists, plus any author-declared
sentinel strings. Authors can then ask "which units produced no phrases?" or
"which applications have no referee report?" without adding a derived column
to their store.

## Motivation

The four filter types (`categorical`, `boolean`, `date_range`, `contains`;
`working_indices` in `referia/assess/web_review.py`) all test a field's
*value*. None asks whether a field has a value at all, which is the first
question a reviewer asks of an extract or populate output: which rows are
done, and which came back empty?

In dods-pub-dialogue `02_extract`, each unit has a `concern_phrases` list.
Of 12,172 units, 5,785 have an empty list. Seeing those rows needed a study
change: the extract compute now returns `n_concerns` and `has_concerns`, the
output store gained four columns, and a one-off script backfilled the rows
extracted before that change. That is store schema bent to serve a listing
view, which runs against the *authoritative store and views* tenet in
lynguine. The same pattern recurs wherever a reviewer wants "rows not yet
populated": LLM summaries, referee reports, scores.

A boolean filter on the raw field does not work. `_coerce_bool_cell` maps a
list or a free-text string to `None`, so both True and False exclude every
row.

## Detailed Description

### Configuration

```yaml
filters:
  - field: concern_phrases
    type: presence
    label: Concerns
    # optional: strings that count as empty in addition to blanks
    empty_values: [NO_CONCERN, "[]"]
```

Filter-bar state is `"any"` (default), `"filled"` or `"empty"`, and the
form field is `filter__<field>`, matching the boolean filter.
`display.filter_defaults` accepts the same three values.

### Emptiness

A cell is empty when it is:

- `None` or a float NaN;
- a string that is blank after stripping, or that equals (after stripping)
  one of `empty_values`;
- a sized container (`list`, `tuple`, `dict`, `set`, numpy array) of length 0.

Everything else is filled, including `0` and `False`. A zero score is a
value; presence is not truthiness. Authors who want truthiness already have
`type: boolean`.

The predicate is one static method, `WebReviewer._is_empty_cell`, next to
`_coerce_bool_cell`, so the listing and any later consumers (bulk actions,
counts) share it.

### Where it hooks in

- `working_indices`: a `presence` branch alongside `boolean`, reading cells
  through the existing `_cell` helper (focused `get_value`, so it sees
  unsaved edits as other filters do).
- `render_filter_bar`: a select with Any / Filled / Empty.
- `resolve_filter_defaults`: normalise `filled` / `empty` / `any`
  (case-insensitive); unknown values fall back to `any`.

### Out of scope

- Thresholds on list length ("at least 3 phrases"). A numeric range filter
  would be a separate CIP.
- Categorical `values:` filled from the data. Authors still list values by
  hand (the 02_extract year list); worth its own CIP.

## Implementation Plan

1. `_is_empty_cell` with unit tests over the cases above.
2. `presence` branch in `working_indices`; tests on a small frame with
   lists, blank strings, NaN, sentinels and zeros.
3. Filter-bar rendering and `filter_defaults` normalisation; route test for
   `POST /filters` with `filter__<field>=empty`.
4. Document the type wherever the other filter types are documented.
5. In dods-pub-dialogue, replace the `has_*` filters with presence filters on
   the phrase lists and decide whether to keep the `n_*` / `has_*` columns.

## Backward Compatibility

Additive. Configs without `type: presence` behave as before. An unknown
`type` currently falls through to categorical; that stays unchanged for
other strings.

## Testing Strategy

Unit tests for the emptiness predicate and the filter branch, a render test
for the select, and a route test through `POST /filters`. Check the
02_extract counts against the backfill: 5,785 units with no concerns and
8,127 with no benefits on the current store.

## Related Requirements

- REQ-0017: an inline list remains usable when the working set is large.
  Narrowing a large working set to its empty or filled rows is part of
  keeping it usable.

## Implementation Status

- [x] `_is_empty_cell` and tests
- [x] `working_indices` branch and tests
- [x] Filter bar and `filter_defaults`
- [x] Documentation
- [ ] dods-pub-dialogue migration

## References

- `referia/assess/web_review.py`: `working_indices`, `_coerce_bool_cell`,
  `resolve_filter_defaults`
- `referia/web/render.py`: `render_filter_bar`
- CIP-0010 (catalog listing, boolean `complete` filter), CIP-001C
  (`date_range` and `filter_defaults`)
