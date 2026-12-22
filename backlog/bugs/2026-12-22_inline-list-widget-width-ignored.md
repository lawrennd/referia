---
id: "2026-12-22_inline-list-widget-width-ignored"
title: "inline_list: IntText layout width ignored, fields wrap three per line"
status: "Proposed"
priority: "Low"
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
- layout
---

# Task: Honour widget widths in listing rows

## Description

In `inline_list` rows, IntText widgets render in a fixed grid of about
three per line regardless of `layout: {width: ...}` (150px and 80px look
identical). Twelve to eighteen page-range boxes per candidate therefore
take five or six lines, which makes scanning a long listing slow.

## Acceptance Criteria

- [ ] `layout.width` on review widgets is applied inside listing rows.
- [ ] Narrow numeric widgets flow so that first/last pairs can sit side by
      side (for example, six or more boxes per line at 80px).

## Implementation Notes

Confirmed after a fresh server start: with `width: 80px` the rendered
input is 168px wide with no inline style, so the width never reaches the
row markup. Likely in the listing row widget rendering in `referia/web`.

## Related

- Trial config: OneDrive `referia/.scratch_scan/pdfpages/_referia.yml`
