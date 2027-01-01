---
id: "2027-01-01_run-top-level-compute-first-record-only"
title: "A run keeps only the first record up to date unless the page is an inline list"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "bugs"
related_cips: ["002D", "0044"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- compute
- runner
- provenance
---

# Task: Run top-level compute for every record in `referia run`, whatever the layout

## Description

`referia run` opens a stage with `WebReviewer`, which runs the top-level `compute:` at load.
With `display: layout: inline_list` it covers every record. With any other layout, including
the default, it covers only the first. The web app runs it for the others as they are opened
(`2026-12-28_top-level-compute-first-record-only`), but a run opens no pages, so they are
missed.

This matters when the compute marks results as out of date, for example by comparing a file's
hash with the stored one and ticking the field that a button names in `refresh_if`. A change to
any record but the first is not noticed. The old result stays, and the run is recorded as
`completed`. A check on the same field passes too, because the field was not worked out again.

A setting for how a page looks should not decide which records a run keeps up to date.
CIP-002D says that runs cover every row, and CIP-0044 (rule 5) says that the top-level
`compute:` keeps a value up to date.

**Reproduced on 2027-01-01** at `b4a4f50`, in a temporary copy of the `01_chunk` stage of
`dods-pub-dialogue` with three synthetic reports. Its `check_source_current` has
`refresh: true` and ticks `refresh_segment`. After a first run, the files of the second and
third reports were replaced, and the stage was run again:

| Layout | Replaced reports | Exit code | Check for out-of-date text |
|---|---|---|---|
| `inline_list`, as in the study | segmented again | 0 | passes, correctly |
| `side_by_side`, the only change | old text kept | 0 | passes, wrongly |

The `inline_list` row was run on 2026-12-31, at `9304985`.

**Effect in studies.** `dods-pub-dialogue` is safe only because of its layout. Another study had
the fault, and now works round it with a `PopulateButton` that covers every row, listed first in
`execute:`.

## Acceptance Criteria

- [x] In a run, top-level entries with `refresh: true` or `memo: inputs` are worked out for every
      record before the stage's first button, in every layout
- [x] A change to the last record's input is noticed: its box is ticked, its result is replaced
      and the other records keep theirs
- [x] The dry run counts those records as rows to run
- [x] A run does not fill in blanks, such as today's date, on records that it did not fill in
      before
- [x] Loading a side-by-side page in the web app still runs no record that is not opened
- [x] `inline_list` stages behave as now, and do not run each entry twice
- [x] An entry that fails for any record is reported in the run summary with that record, and does
      not leave the stage looking up to date
- [x] The case above is a test that covers both layouts and fails without the fix

## Implementation Notes

- The code is `_run_interface_compute_all_rows` in `referia/assess/web_review.py`, which returns
  unless the layout is `inline_list`. `open_stage_reviewer` in `referia/assess/pipeline_run.py`
  is used by both the run and the dry run, so a fix there would cover both.
- **Only entries that keep a value up to date.** Most surveyed top-level entries only fill in
  blanks, often with today's date (CIP-0044). Running those for every record would date records
  that nobody has opened. This is the proposed rule, and it needs Neil's agreement.
- `set_index` also runs pre-computes, which can be slow or repeat analysis. Suspend them while
  visiting the records, as the listing code does.
- A stage whose buttons are all `grain: corpus` visits only the first row, to avoid work for each
  row of a large table. Decide whether its top-level entries should still cover every record.
- An entry whose function has the effect `external` must not start calls for every record. CIP-0044
  already says that such work belongs on a button. Refuse it or leave it out, and say so.
- Until this is fixed, `referia check` could warn about a stage that has `execute:`, a top-level
  entry with `refresh` or `memo`, and a layout other than `inline_list`.

## Related

- CIP-002D: the shared runner
- CIP-0044: where a compute belongs
- `2026-12-28_top-level-compute-first-record-only`: the same fault in the web app, fixed
- `2026-12-31_ticked-rows-with-empty-input-keep-old-results`: another way for a run to keep old
  results without saying so

## Progress Updates

### 2027-01-01

Found while checking whether `dods-pub-dialogue` notices a replaced report that is not the first.

Fixed on `fix/run-compute-every-record`, following the proposed rule: a run covers every record
for entries with `refresh: true` or `memo: inputs`, and not for those that only fill in blanks.

- `update_every_record` in `referia/assess/runner.py` is called by the run and the dry run, after
  the stage opens and before its first button. The web app does not call it.
- A stage whose buttons are all `grain: corpus` also covers every record, because its button reads
  whole columns.
- Outside an `inline_list`, an entry that is `external`, or whose effect is not known, is run for
  the first record only, and a warning names it. An `inline_list` runs it for all, as before.
- A record that raises is a failed row, and the other records carry on. With `on_error: empty` it
  is a warning, because the author asked the run to continue.
- If the first record raises, or any in an `inline_list`, the stage does not open, as before. The
  error now names the record.
- An entry that appends to a value is not run for the other records.

`referia check` needs no new warning, because the fault it would report is gone.
