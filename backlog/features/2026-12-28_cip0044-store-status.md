---
id: "2026-12-28_cip0044-store-status"
title: "Add store_status: true"
status: "Completed"
priority: "Medium"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "features"
related_cips: ["0044", "0017"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- compute
- config
---

# Task: Add store_status: true

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

This is step 3 of CIP-0044. Store status describes the files of a stage, but it is set up
as a pre-compute with `refresh: true`, so it is worked out again each time a record is
opened. It is also a field of the record, so a configuration that lists it under
`columns:` can save it. With `store_status: true` it is worked out for the whole stage.

## Acceptance Criteria

- [x] Views read `store_status` as they do now, for every record
- [x] It is worked out once after a load, whatever the number of records, and again after
      Reload, Save and a populate run. Opening records does not work it out
- [x] It is never written to a store, and is not an unsaved change
- [x] A failure gives the status bar warning, and the record is still shown
- [x] Configurations that use the pre-compute work as before, and `referia check` tells
      them about the setting

## Related

- CIP-0044
- `2026-12-28_cip0044-check-warnings`
- `2026-12-28_store-status-pre-compute-is-empty`

## Progress Updates

### 2026-12-28

Done on `cip0044-store-status`. The value is worked out when a view first reads it, so a
review that does not show it does no work. It is not a column, so views read it without
listing it under `columns:`.

The pre-compute that this replaces was found to give an empty result already. That is
logged as its own bug, and is not changed here. `referia check` gives the 30 surveyed
configurations that use it a warning that names the setting.

Merged in referia PR 208. The first advice was to take the field out of `columns:` in every
case. That stops a review loading if `strict_columns` is on and its saved file has the
column, so the docs and the warnings now say when to leave it.
