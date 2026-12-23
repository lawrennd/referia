---
id: "2026-12-23_control-field-edit-timestamps"
title: "Edit timestamps are written for control fields such as the refresh_if checkbox"
status: "Proposed"
priority: "Low"
created: "2026-12-23"
last_updated: "2026-12-23"
category: "bugs"
related_cips: []
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- timestamps
- populate
---

# Task: Edit timestamps are written for control fields such as the refresh_if checkbox

## Description

`WebReviewer._value_updated` (`referia/assess/web_review.py`) writes
`<column>_modified` and, when absent, `<column>_created` for every column
changed through `set_value`. These timestamps record when a person edited a
review field. `_clear_refresh_if` (`referia/web/routes.py`) also goes through
`set_value` when it unticks the `refresh_if` checkbox after a successful
populate, so the control checkbox gets edit timestamps too.

On dods-pub-dialogue the result is `refresh_modified` and `refresh_created` in
`_data/corpus/corpus_metadata.yml`. They record a UI control, not data, and add
noise to an authoritative output store.

Lynguine CIP-0032 (persisted input memo) keeps referia's edit timestamps as the
human audit trail and records compute times separately in the `memo_cache`
store. That division is clearer if edit timestamps are written only for fields
a person actually edits.

## Acceptance Criteria

- [ ] Clearing a `refresh_if` checkbox after populate does not write
      `<field>_modified` or `<field>_created`.
- [ ] Ordinary review field edits still write both timestamps as today.
- [ ] Jupyter `Reviewer.value_updated` and web `WebReviewer._value_updated`
      behave the same way.
- [ ] Test covering the populate path with `once` / `refresh_if`.

## Implementation Notes

Two approaches:

1. Clear the checkbox without the on-change side effects, for example a
   `set_value(..., trigger_update=False)`-style path in `WebReviewer`, as the
   Jupyter reviewer already has.
2. Skip timestamps for fields that are named as `refresh_if` targets in the
   interface.

The first is more explicit and does not depend on the interface layout.

## Related

- Lynguine CIP-0032, section 13 (relationship to referia timestamps)

## Progress Updates

### 2026-12-23

Task created with Proposed status, from the CIP-0032 timestamp review.
