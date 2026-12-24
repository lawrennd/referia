---
id: "2026-12-24_web-save-refreshes-computed-fields"
title: "Web Save refreshes computed fields in the browser"
status: "Proposed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
category: "features"
related_cips: ["000B"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- features
- web
- htmx
---

# Task: Web Save refreshes computed fields in the browser

## Description

Issue 1 of `backlog/documentation/2026-07-14_web-interface-event-architecture.md`.
`POST /save` applies every form value with `set_value`, which runs combinator
and timestamp computes, then returns only the "Saved" banner. Computed fields
are correct in memory and on disk, but the browser shows their old values
until the reviewer reloads or changes record.

## Acceptance Criteria

- [ ] The `/save` response includes out-of-band swaps for the widgets whose
      values changed during the save.
- [ ] Widgets whose values did not change are not rebuilt, so focus is kept.
- [ ] A route test covers a combinator field that changes on Save.

## Implementation Notes

Either have `set_value` report the fields it changed, or call
`affected_widgets` for each field the save applied and de-duplicate.

## Related

- CIP: 000B
- Documentation: `backlog/documentation/2026-07-14_web-interface-event-architecture.md`

## Progress Updates

### 2026-12-24

Task created with Proposed status, split out of the event-architecture write-up.
