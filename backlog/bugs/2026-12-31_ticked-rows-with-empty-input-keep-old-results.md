---
id: "2026-12-31_ticked-rows-with-empty-input-keep-old-results"
title: "A row marked for refresh keeps its old result when its input is now empty"
status: "Proposed"
priority: "High"
created: "2026-12-31"
last_updated: "2026-12-31"
category: "bugs"
related_cips: ["002D"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- runner
- populate
- provenance
---

# Task: Do not leave an old result on a row whose input is now empty

## Description

A `PopulateButton` can skip rows with no input (`skip_empty`) and rerun rows that are marked
out of date (`refresh_if`). When a row had a result and its input later becomes empty,
`skip_empty` wins. The row keeps its old result, the run reports no failures and is recorded
as `completed`, and the next stage reads a result that no longer matches the input.

`run_populate_step_batch` and `plan_populate_button` in `referia/assess/runner.py` both test
`skip_empty` after deciding that a ticked row should run, and drop it. `--refresh` goes
through the same test. The single-row button in `referia/web/routes.py` answers "No points to
classify", so the old result cannot be cleared from the page either.

**Reproduced on 2026-12-31** at `9449159`, with a synthetic reviewer, `skip_empty: inp` and
`refresh_if: again`. `runner.py` is the same on `origin/main`. Both rows are ticked:

| Row | Input | Result before | Result after a run | With `--refresh` |
|---|---|---|---|---|
| `r0` | `a` | `x` | recomputed | recomputed |
| `r1` | empty | `old` | `old`, box still ticked | `old`, box still ticked |

The dry run does not list `r1` either, so nothing tells the analyst that it is out of date.

**Effect in a study.** In `dods-pub-dialogue`, 154 units had phrases from an earlier extraction
and none from the current one. The embedding stage marked them out of date and skipped them,
and 527 old phrases (about 1% of the corpus) were clustered. The study now works round this by
exploding only the phrases that the current extraction has. Other studies with the same
pattern are still exposed.

## Acceptance Criteria

- [ ] After a run, a ticked row whose input is empty no longer holds a result made from an earlier input, and its box is cleared
- [ ] The same holds with `--refresh` and for the single-row button on the page
- [ ] A row with an empty input and no result is still skipped, and is not counted as work to do
- [ ] Clearing a row makes no external call
- [ ] The dry run and the run summary say how many rows were, or will be, cleared
- [ ] A run cannot be reported as complete, without a warning, while rows of a stage it ran are still marked out of date
- [ ] The case above is a test, and it fails without the fix

## Implementation Notes

- Two ways to clear the row: run the compute on the empty input, or write an empty value to
  the target. Not every compute accepts an empty input, and one that calls a service might
  still make the call, so writing the empty value looks safer.
- A compute can write several fields (`compute_output_fields`). All of them need clearing, not
  only the target.
- Rows are ticked by hand as well as by a check on load. If a target can hold a result that
  someone typed, clearing it would lose work. Decide whether only rows ticked by a compute
  are cleared.
- The warning about rows still out of date is useful without the rest, and could come first.

## Related

- CIP: 002D (the shared runner). It says that a run includes filled rows whose Refresh box is
  ticked
- Backlog: `2026-12-22_populate-badge-counts-empty-rows` (how rows with no input are counted)

## Progress Updates

### 2026-12-31

Found when the phrases clustered in `dods-pub-dialogue` were compared with its extracts.
