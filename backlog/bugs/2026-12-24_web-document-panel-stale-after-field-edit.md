---
id: "2026-12-24_web-document-panel-stale-after-field-edit"
title: "Document panel keeps the old PDF after a page-range field edit"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
category: "bugs"
related_cips: ["000B"]
owner: "Neil D. Lawrence"
dependencies: ["2026-12-21_editpdf-extract-stale-after-range-change"]
tags:
- backlog
- web
- documents
- pdf
- editpdf
---

# Bug: document panel keeps the old PDF after a page-range field edit

> Backlog tasks are DOING the work defined in CIPs (HOW).
> Linked CIP: 000B (web display).

## Description

Editing `pages.last` (or `pages.first`, the PDF `field`, or a PDF entry's
`visible_if`) updated the stored value, but the Documents panel was not
re-rendered. The iframe kept its old URL, so expanding or collapsing the
entry showed the previously loaded extract. The reviewer had to Save and
Reload, or refresh the page, to see the new range.

The field-update response (`POST /field/{column}`) only swapped dependent
widgets, viewer highlights and the nav document buttons.

## Acceptance Criteria

- [x] A field edit that a PDF entry depends on swaps in a re-rendered
      Documents panel (out-of-band), in single-config and root mode.
- [x] `editpdf` iframe URLs carry the page range, so a new range loads a new
      document instead of the cached one.
- [x] Unrelated edits do not touch the panel, so loaded iframes stay put.
- [x] Open/closed state of each entry survives the swap.
- [x] Tests cover the route, the root prefix, hidden entries and render errors.

## Implementation Notes

- `WebReviewer.pdf_entry_columns()` lists the dependency columns;
  `list_pdf_entries()` adds `pages` for `editpdf` entries with a set range.
- `review_panel.html` always renders `#document-panel-slot`, so an entry that
  becomes visible has a swap target even when the panel started empty.
- `_document_panel_oob` in `routes.py` renders the panel and returns it with
  `hx-swap-oob="innerHTML"`; the existing `persistDetails` script reapplies
  open state on `htmx:afterSettle`.
- Inline-list layouts are skipped: their documents live on listing rows.

## Related

- CIP: 000B
- Backlog: `2026-12-21_editpdf-extract-stale-after-range-change`

## Progress Updates

### 2026-12-24

Reported in manual testing; fixed with an out-of-band document-panel swap.
