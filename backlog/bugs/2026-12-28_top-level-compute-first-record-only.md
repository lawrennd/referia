---
id: "2026-12-28_top-level-compute-first-record-only"
title: "Top-level compute runs for the first record only in the web reviewer"
status: "Proposed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "bugs"
related_cips: ["0035", "0044"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- compute
- web
---

# Task: Run top-level compute for each record that is opened

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

`WebReviewer` runs the top-level `compute:` at load and at Reload, for the record chosen
at that moment. Choosing another record runs its pre-computes, but not the top-level
`compute:`. In a side-by-side review, every other record keeps blank or old values, and
nothing reports it.

The `inline_list` layout is not affected, because `_run_interface_compute_all_rows` runs
every record at load.

To reproduce, use an input with three records and this configuration, then open each
record:

```yaml
compute:
- field: Note
  function: render_liquid
  args:
    template: "Hi {{ name }}"
  row_args:
    name: Name
```

Only the first record gets a `Note`.

A survey on 2026-12-28 found 86 configurations with a side-by-side layout and a top-level
`compute:` that fills a field of the record. It did not check how many have more than one
record. Most fill in today's date.

## Acceptance Criteria

- [ ] Opening a record runs the top-level `compute:` for that record
- [ ] Loading a side-by-side review does not run it for records that are not opened
- [ ] Building a list of records does not run it
- [ ] A value that is already there is kept, unless the entry has `refresh: true` or
      `memo: inputs`
- [ ] `inline_list` still runs every record at load
- [ ] Tests cover opening a second record, in both layouts

## Implementation Notes

- **Do not run every record at load.** Entries that use `today` would then put a date on
  records that nobody has opened.
- The fix changes what existing configurations do. Opening a record will start to fill in
  fields such as dates, and the next Save will write them. That is what the
  configurations ask for, but the release notes should say so.
- Listing code calls `set_index` for each record, with the pre-computes suspended. The
  new call must be suspended in the same way.
- CIP-0035 (Phase 3) replaces what `set_index` triggers with explicit calls for a named
  record. If that comes first, do this there.
- Running a compute after an edit is not part of this task. See CIP-0044.

## Related

- CIP-0044: where a compute belongs
- CIP-0035: address records explicitly in web requests
- `2026-12-22_inline-list-load-compute-soft-fill`
- `2025-12-21_top-level-compute-execution`

## Progress Updates

### 2026-12-28

Found while reviewing CIP-0044. Reproduced on `main`.
