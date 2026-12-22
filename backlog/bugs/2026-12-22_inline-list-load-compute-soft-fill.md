---
id: "2026-12-22_inline-list-load-compute-soft-fill"
title: "inline_list: top-level compute (refresh: false) does not soft-fill unfilled rows on load"
status: "Proposed"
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
- compute
---

# Task: Soft-fill unfilled rows from top-level compute in listings

## Description

A top-level `compute:` entry with `refresh: false` (multi-output
`pdf_outline_ranges` over 12–18 columns) is expected to fill empty cells
when the stage loads. In the `inline_list` web layout, rows without saved
values show `0` in every IntText instead, until a PopulateButton is
pressed. Because 0 is also the "section absent" convention, an
unextracted row is indistinguishable from a genuinely empty one.

## Acceptance Criteria

- [ ] On load, rows with missing target values are filled by top-level
      computes with `refresh: false`; saved values are untouched.
- [ ] Or, if load-time compute is intentionally skipped for listings, IntText
      shows an empty box (not 0) for missing values, and this is documented.
- [ ] Test covering a multi-output compute in an `inline_list` stage.

## Implementation Notes

Check whether multi-output (`field` as a list) computes are run at load
and whether IntText coerces NaN/None to 0 at render time.

## Related

- Trial config: OneDrive `referia/.scratch_scan/pdfpages/_referia.yml`
- Panel stages: `applications/panel/2026-27/{mphil,phd}/pdfpages/_referia.yml`
