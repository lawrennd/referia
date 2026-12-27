---
id: "2026-12-26_web-writes-use-shared-cursor"
title: "Side-by-side edits can be written to another record"
category: "bugs"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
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

By reading the code, the edit goes to record 2 and tab A shows "Updated". This
has not yet been reproduced in a running server, so start with a failing test.

Single-record populate, generate-document, edit-pdf and redact-pdf act on the
shared current record in the same way. `inline_list` rows already post `index`.

## Acceptance Criteria

- [ ] A failing two-client test exists before the fix
- [ ] Field, populate, generate-document, edit-pdf and redact-pdf posts carry `index` in every layout
- [ ] Plotly clicks sent through `postField` carry `index`
- [ ] A record-level write without `index` is refused and changes nothing
- [ ] Writes to parameters and singleton stores still work without `index`
- [ ] Side-by-side widget ids are unchanged
- [ ] Root-server routes behave the same as single-config routes

## Implementation Notes

Do not just pass `record_index` to the side-by-side `render_form`. It also adds a
suffix to every widget id and changes the populate swap target. Separate the
address (always sent) from the scope (`inline_list` only).

The panel can expose the record as a data attribute for `postField` to read.

This fixes where writes go. A panel refresh can still show the record another
tab moved to until the CIP-0035 read work is done.

## Related

- CIP: 0035 (Phase 1)
- Requirement: REQ-001C

## Progress Updates

### 2026-12-26

Task created with Proposed status.
