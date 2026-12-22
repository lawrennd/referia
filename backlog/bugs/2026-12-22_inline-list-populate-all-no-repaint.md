---
id: "2026-12-22_inline-list-populate-all-no-repaint"
title: "inline_list: PopulateButton 'all filtered' does not repaint rendered rows"
status: "Completed"
priority: "Medium"
created: "2026-12-22"
last_updated: "2026-12-22"
category: "bugs"
related_cips: []
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- inline_list
- populate-button
---

# Task: Repaint inline_list rows after a bulk PopulateButton run

## Description

With `display.layout: inline_list`, a review `PopulateButton` with
`all: true` shows an "… all filtered" chrome action. Running it updates
the server-side data (the classified counter moves to 17/17, and a page
reload shows the new values), but the rows already rendered on the page
keep their old widget values. A per-row PopulateButton click does repaint
its own row.

Found while trialling a page-range scan page for the panel `pdfpages`
stage (multi-output `pdf_outline_ranges` filling 12–18 IntText fields
per row).

## Acceptance Criteria

- [ ] After an "all filtered" PopulateButton run, every rendered row in the
      listing shows the updated target values without a manual reload.
- [ ] Rows loaded later through `list_paging: append` also show updated values.
- [ ] Test covering bulk populate in `inline_list` layout.

## Implementation Notes

Either swap the listing body after the bulk run or return out-of-band
swaps for each rendered row. Multi-output computes (list `field`) touch
several widgets per row, so the repaint must cover all of them, not only
`target`.

## Related

- Trial config: OneDrive `referia/.scratch_scan/pdfpages/_referia.yml`
- lynguine `pdf_outline_ranges(fields=...)` (lynguine cfcc2a9)

## Progress Updates

### 2026-12-22
Completed in 4d892fd. On inline_list layouts without detail fields, per-row
Populate and Populate-all now return the status chip plus out-of-band swaps of
each populated row's widgets (row-scoped ids), so rows appended by Load more
repaint too. Layouts with detail fields still re-render the review panel.
Verified live on the PhD pdfpages stage.
