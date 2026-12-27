---
id: "2026-12-26_web-writes-use-shared-cursor"
title: "Side-by-side edits can be written to another record"
category: "bugs"
status: "Completed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0035"
---

# Task: Side-by-side edits can be written to another record

## Description

In the side-by-side layout, a field post does not say which record it is for.
The server writes it to its current record, which is shared by every browser and
tab on that page.

To reproduce:

1. Open record 1 in tab A.
2. Open record 2 in tab B.
3. Edit a field in tab A.

The edit goes to record 2 and tab A shows "Updated". Found by reading the code on
2026-12-26 and reproduced on 2026-12-27, in a two-client test and in Chrome with
two tabs.

Single-record populate, generate-document, edit-pdf and redact-pdf act on the
shared current record in the same way. `inline_list` rows already post `index`.

## Acceptance Criteria

- [x] A failing two-client test exists before the fix
- [x] Field, populate, generate-document, edit-pdf and redact-pdf posts carry `index` in every layout
- [x] Plotly clicks sent through `postField` carry `index`
- [x] A record-level write without `index` is refused and changes nothing
- [x] Writes to parameters and singleton stores still work without `index`
- [x] Side-by-side widget ids are unchanged
- [x] Root-server routes behave the same as single-config routes

## Implementation Notes

Do not just pass `record_index` to the side-by-side `render_form`. It also adds a
suffix to every widget id and changes the populate swap target. Separate the
address (always sent) from the scope (`inline_list` only).

The panel declares its record once, in `hx-vals` on the two-column block, the
listing intro and the document buttons. HTMX passes `hx-vals` down to child
elements, so `render.py` did not change. The record selector stays outside these
blocks, because an inherited `index` would override the one it sends. The same
elements carry `data-record-index`, which `postField` reads.

Panel posts also send `_referia_scope=panel`. Per-row controls do not, which tells
the server whether to use row-suffixed ids in its response.

This fixes where writes go. A panel refresh can still show the record another
tab moved to until the CIP-0035 read work is done.

## Related

- CIP: 0035 (Phase 1)
- Requirement: REQ-001C
- CoE: `2026-12-27_web-edit-written-to-other-record`

## Progress Updates

### 2026-12-26

Task created with Proposed status.

### 2026-12-27

Fixed. A record-level write must name its record, or it is refused. New tests in
`tests/test_web_record_address.py` cover single-config and root mode. Older tests
that posted without a record now send one, as a page does.

Checked in Chrome with two tabs. Before the fix, two edits made on record 1 were
saved to records 2 and 3. After it, typed edits, viewer dropdowns and Plotly clicks
were all saved to the record on their own page.

Not covered here: a panel refresh, such as Reload, can still move a tab to the
record another tab opened. The page then shows and edits that record consistently.
See `2026-12-26_cip0035-read-by-index`.
