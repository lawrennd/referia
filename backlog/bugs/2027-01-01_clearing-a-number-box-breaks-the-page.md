---
id: "2027-01-01_clearing-a-number-box-breaks-the-page"
title: "Clearing a number box breaks the page"
category: "bugs"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips: []
---

# Task: Clearing a number box breaks the page

## Description

A browser sends an empty string when a number box is cleared. `_coerce_form_value` cannot turn
that into a number, so it stores the empty string in the number column. Then:

- the page returns 500, because `_render_int_text` calls `int("")`
- Save writes `''` to the store, so the page still fails after a restart
- a compute that takes the value as an `int` or `float` raises, because lynguine does not treat
  an empty string as missing

vongole CIP-000B gives a function's default for a missing number, but an empty string never gets
that far. Its page checks found this fault.

## Acceptance Criteria

- [x] Clearing an integer or decimal box stores a missing value
- [x] The page still opens, before and after Save and in a new server
- [x] A compute that reads the cleared number uses its own default
- [x] A missing number is shown as an empty box, not as 0
- [x] A page whose store already holds `''` in a number box opens
- [x] Zero is still stored and shown as zero
- [x] Tests cover these for records and parameters

## Implementation Notes

A missing number used to be shown as 0, so a box could show 0 while the page used another value.

A store that already holds `''` opens only if no compute reads that value. Otherwise replace the
`''` with `null` by hand. referia does not write it any more.

Text that is not a number (`"oops"`) is stored as before.

## Related

- vongole: CIP-000B, `2026-12-20_cip000b-release`

## Progress Updates

### 2027-01-01

Task created. Fixed on branch `clear-number-box`: an emptied number is stored as missing, and a
missing number is shown as an empty box.

Checked on copies of two study pages that fit clusters. With the number of clusters cleared and
saved, each page opens in a new server, shows an empty box and fits the default of 64.
