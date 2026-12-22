---
id: "2026-12-22_populate-badge-counts-empty-rows"
title: "Populate-all badge counts rows with no input as unfinished"
status: "In Progress"
priority: "Medium"
created: "2026-12-22"
last_updated: "2026-12-22"
category: "bugs"
related_cips: ["0020", "0021"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- web
- populate
---

# Task: Populate-all badge counts rows with no input as unfinished

## Description

The listing badge for a `PopulateButton` with `all: true` reads
`filled/total classified`. Rows skipped by `skip_empty` (no input to
process) are never filled but still count in `total`, so a finished run
looks incomplete. On dods-pub-dialogue `02_embed` every unit with phrases
was embedded, yet the badge read `7145/11240 classified`: the other 4095
units have no phrases to embed.

The word "classified" is also fixed, although the badge now serves
embedding and other populate actions.

## Acceptance Criteria

- [ ] Rows that are unfilled and have an empty `skip_empty` input are left out
      of the badge denominator and reported separately (`· N empty`).
- [ ] The same counting applies to the listing badge and to the progress
      chip's out-of-band badge during populate-all.
- [ ] `args.filled_label` sets the badge word; the default stays
      `classified` so existing pages read as before.
- [ ] Tests cover the empty count and the label.

## Implementation Notes

Count empty inputs from the partition Series, as `_count_filled_target`
does, so listing render does not `set_index` per row.

## Related

- CIP: 0020 (listing classified-so-far badge), 0021 (rolling populate-all)

## Progress Updates

### 2026-12-22

Task created and implementation started on branch
`populate-badge-empty-rows`.

Implemented: `_populate_badge_text` / `_populate_filled_label` in
`render.py`; `_count_empty_inputs` / `_populate_empty_counts` in
`routes.py`, threaded into the listing, side-by-side chrome and progress
chip (with `n_empty` kept across paused resumes). Tests added; full suite
passes (1606 passed). Awaiting check in a live page before Completed.
