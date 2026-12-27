---
id: "2026-12-27_listing-dropdown-options-empty"
title: "Dropdowns with options_field are empty on inline_list pages"
status: "In Progress"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0020"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- inline-list
---

# Task: Give inline_list dropdowns their options

## Description

A `Dropdown` whose choices come from another column (`options_field`) has no
options on an `inline_list` page, so a reviewer cannot choose anything.

`listing_row_fields` limits each row to the columns its widgets need. It does
not include the columns named by `options_field` or `options_labels_field`, so
the renderer finds no options and draws an empty `<select>`. The form layouts
read the whole row and are not affected.

## Acceptance Criteria

- [x] `listing_row_fields` includes the `options_field` and
      `options_labels_field` columns
- [x] A regression test covers both
- [ ] The fix is merged

## Related

- CIP: 0020

## Progress Updates

### 2026-12-27
Found while reviewing a study whose decisions depend on the row. Fixed on
branch `fix-listing-dropdown-options`.
