---
id: "2026-12-24_filters-in-form-layouts"
title: "Apply filters to next/previous navigation in form layouts"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
category: "features"
related_cips: ["0020"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- features
- web
- filters
- navigation
---

# Task: Apply filters to next/previous navigation in form layouts

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).
> Related CIP: 0020 (listing, filters and sort).

## Description

`filters:`, `sort:` and `display.filter_defaults` only take effect in the
`inline_list` layout. `WebReviewer.working_indices()` applies them, but
`_panel_response_context` in `referia/web/routes.py` builds the index
selector and the next/previous position from `reviewer.index_list()`, which
is unfiltered. A stage that reviews one record per page therefore always
steps through every row, whatever the filters say.

This is a common multi-stage pattern. An earlier stage records a decision
("pass to the next round", "include", "needs a second opinion") and the next
stage should only visit the rows that were passed. Today the only workaround
is to review from a separate `inline_list` view stage that carries the
filter, and open each record from there.

Worked example: `applications/2026-12-17_cst-aiml-uto`. The `sift1` stage
records a `Sift1 Pass` checkbox (126 passed, 98 not, 46 to decide). The
`triage` list filters to `sift1Pass: true` and shows 126 rows, but the
`sift2` form, which inherits `sift1`, still navigates all 270 candidates.

## Acceptance Criteria

- [x] In `side_by_side` and other non-list layouts, the index selector and
      next/previous controls iterate `working_indices()` when `filters:` or
      `display.filter_defaults` are configured, and `index_list()` otherwise
      (no change for existing configs).
- [x] A filter bar is available in form layouts, or the configured
      `filter_defaults` apply without one. Decide which in the CIP-0020
      update; the minimum is that `filter_defaults` work.
- [x] The position display ("n of N") counts the filtered set.
- [x] If the current row is outside the filtered set (for example after a
      filter change or after saving a value that removes it from the filter),
      the view moves to the nearest in-set row. It does not silently show
      an excluded row and does not error.
- [x] Saving a row that drops out of the filter does not lose the save.
- [x] `inherit` does not carry `filters:` or `display` into a child unless
      the child lists them (already the case; add a test so it stays so).
- [x] Tests cover boolean and categorical filters in a form layout, empty
      result sets (a clear "no rows match" message), and the unchanged
      behaviour when no filters are configured.
- [x] Docs: the CIP-0020 filter section states which layouts honour filters.

## Implementation Notes

- Navigation sites: `_panel_response_context` (`routes.py` around line 575,
  `nav_indices = indices`), the index-selector routes (around lines 1424 and
  3384), and any next/previous handlers. Replace direct `index_list()` use
  with a single helper, for example `_navigation_indices(reviewer)`, that
  returns `working_indices()` and falls back to `index_list()` on error.
  `_working_index_list` already does the fallback.
- `working_indices()` temporarily moves the current index while evaluating
  filter cells. Check this does not disturb navigation state when called on
  every panel render in a form layout, and consider caching per filter
  state, since the stage may have a few hundred rows and recomputes on each
  request.
- Blank or NaN cells in boolean filters count as false
  (`_coerce_bool_cell`), so an undecided row is excluded by a
  `true` filter. Keep that rule and document it.
- An alternative is a first-class `display.navigate: filtered` switch. The
  default of honouring filters when present is simpler, but opting in is
  the safer migration if any existing config defines filters in a form
  layout for another purpose.
- Filters read the stage's own and inherited columns (for example
  `sift1Pass` from a parent output), so no inherit change is needed.

## Related

- CIP: 0020
- Application using the workaround:
  `applications/2026-12-17_cst-aiml-uto/triage/_referia.yml`
- Code: `referia/assess/web_review.py` (`working_indices`,
  `resolve_filter_defaults`), `referia/web/routes.py`
  (`_panel_response_context`, `_working_index_list`)

## Progress Updates

### 2026-12-24

Task created with Proposed status after the cst-aiml-uto sift1 "pass to
sift2" filter showed that filters do not reach form-layout navigation.

Implemented on branch `cip0020-form-layout-filters`.
`WebReviewer.navigation_indices()` returns `working_indices()` (with
precompute/postcompute hooks suspended for the scan) when `filters:` or
`display.filter_defaults` are set, else `index_list()`. Form layouts use it
for the selector, counter, `/indices` and populate-all; show the filter bar;
snap an excluded current row to the nearest in-set row; and render "No records
match the current filters." for an empty set. Tests:
`tests/test_form_layout_filters.py` and two `navigation_indices` cases in
`tests/test_web_reviewer.py`. CIP-0020 gains a "Which layouts honour filters"
section.
