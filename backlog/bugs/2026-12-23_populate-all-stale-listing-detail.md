---
id: "2026-12-23_populate-all-stale-listing-detail"
title: "Populate-all leaves listing detail and summary stale for filled rows"
status: "Proposed"
priority: "Medium"
created: "2026-12-23"
last_updated: "2026-12-23"
category: "bugs"
related_cips: ["0020", "0021"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- populate
- inline_list
---

# Task: Populate-all leaves listing detail and summary stale for filled rows

## Description

On an `inline_list` page with a `detail_field`, a `PopulateButton` with
`all: true` fills rows but the open page does not show the result. The
per-row controls update (the row button greys, as `once` expects), but the
row's detail block and its summary line keep their pre-run content until the
page is reloaded.

On dods-pub-dialogue `01_chunk`, **Segment all** wrote `units` for the
remaining sources to `_chunk_cache.yml.gz`. The badge read 71/71 and each row's
Segment button greyed, yet the newly segmented rows showed no **Units** section
and no "N paragraphs" summary. A fresh render of every row from the server shows
the units, so the data is correct and only the open page is stale.

The cause is in `_run_populate_all_and_respond` (`referia/web/routes.py`). It
returns the progress chip plus `_listing_row_oob_parts(reviewer, populated)`,
which re-sends only the row's extra widgets (`listing_row_extra_specs`). The
detail block (`<details class="entry-detail" data-detail-field=...>`) and the
`desc` span are rendered inside `<li class="inline-entry" data-index=...>`
in `render.py`, and none of them has an id that an out-of-band swap can target.

The single-row path does not show this: `_run_populate_and_respond` repaints
the whole panel when the layout has detail fields ("Row detail bodies have no
swappable id; repaint the panel"). Repainting the panel on every populate-all
batch would lose loaded append pages and reset scroll, so populate-all needs a
row-level swap instead.

## Acceptance Criteria

- [ ] Each rendered inline-list row has a stable, escaped DOM id derived from
      its index.
- [ ] Populate-all responses replace each populated row whole (title, summary,
      detail block, extras) via out-of-band swap, so filled rows show their new
      detail without a reload.
- [ ] Rows not currently in the DOM (not yet loaded by append paging) are
      ignored safely, as now.
- [ ] Row state the user can see is preserved where reasonable (for example a
      detail block the user had expanded).
- [ ] The single-row populate path can use the same row swap instead of a full
      panel repaint, keeping loaded pages and scroll position.
- [ ] Tests cover a populate-all batch on a layout with `detail_field`, checking
      the response carries the updated detail body for each populated row.

## Implementation Notes

- Factor the per-entry markup in `render.py` (around the `li_class =
  "inline-entry"` loop) into a helper that renders one `<li>` with an id, and
  reuse it from both the listing and a new `_listing_row_oob_html`.
- Ids must be safe for arbitrary index strings; the existing widget ids use an
  `f_<index>` style suffix (`btn-widget-segment-f_2004_...`), which may be
  reusable.
- Group headers and select-all rows are separate `<li>` elements and should not
  be affected.
- Related staleness: viewer chrome that reads cached values (for example the
  `01_chunk` **Store status** box, which reads a `store_status` value saved in
  the cache and still says "Cache absent") is not refreshed by populate-all
  either. Treat it as a separate issue unless the row fix covers it naturally.

## Related

- CIP: 0020, 0021
- Previous task: `2026-12-22_populate-badge-counts-empty-rows`
- Observed on: dods-pub-dialogue `01_chunk.md` (Segment all)

## Progress Updates

### 2026-12-23

Task created with Proposed status after Segment all on `01_chunk` filled the
last sources without their units appearing on the open page.
