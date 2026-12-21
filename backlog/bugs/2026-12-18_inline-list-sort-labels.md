---
id: "2026-12-18_inline-list-sort-labels"
title: "inline_list Sort dropdown: date-only labels, Default does not reset"
status: "Proposed"
priority: "Medium"
created: "2026-12-18"
last_updated: "2026-12-18"
category: "bugs"
related_cips: []
owner: "lawrennd"
dependencies: []
tags:
- backlog
- bugs
- web
- inline_list
---

# Task: inline_list Sort dropdown labels and Default reset

## Description

The Sort dropdown in an `inline_list` view labels every `sort:` field as
"Field (newest)" for descending and "Field (oldest)" for ascending. For numeric
fields (for example a publication count) this reads wrongly: "newest" means
"largest first". The dropdown also shows the raw field name rather than a label.

Choosing "Default" (empty value) does not clear a previously chosen `_sort`:
the form parse only sets `_sort` when the value is non-empty
(`referia/web/routes.py`, around the `if sort_val:` branch), so the session
keeps the old single-key sort instead of returning to the configured
multi-key `sort:` list.

Seen in the CST AI/ML UTO triage list (sorting by core-venue count).

## Acceptance Criteria

- [ ] Sort options use "ascending/descending" (or "A–Z/Z–A", "low–high/high–low"),
      or a per-spec `label`, rather than newest/oldest for non-date fields
- [ ] `sort:` specs accept an optional `label` shown in the dropdown
- [ ] Choosing Default removes `_sort` from the session state so the configured
      `sort:` list applies again
- [ ] Tests in `tests/test_web_render.py` / routes tests cover both

## Implementation Notes

Labels are built in `referia/web/render.py` (sort dropdown, ~line 1597).
Detecting dates could use the field's filter type (`date_range`) or a spec
`kind: date`; otherwise default to neutral wording.

## Related

- `referia/assess/web_review.py` `working_indices` (applies `_sort`)

## Progress Updates

### 2026-12-18
Task created with Proposed status.
