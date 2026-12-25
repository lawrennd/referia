---
id: "2026-12-25_cip002f-owned-parameters-linked"
title: "Variant runs stop at their second stage: Save refuses the linked parameters.yml"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-25"
category: "bugs"
related_cips: ["002F"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- variants
- run
---

# Task: Variant runs stop at their second stage

## Description

In link mode, a variant folder links `parameters.yml` for every stage whose
values the variant does not change, including stages the variant owns
(CIP-002F, "Folder contents"). Save writes a stage's `parameters` store as well
as its `output`, so the write guard added in #162 refuses the save of any owned
stage with linked parameters:

```
SharedStoreError: .../_variants/k60/_data/04_grain/parameters.yml is a link to
.../_data/04_grain/parameters.yml; the store is shared with the primary run and
must not be written from a variant
```

The first changed stage has a real `parameters.yml`, so it saves. The next stage
always fails, after its computes have run. On dods-pub-dialogue, `k60` stops at
`04_grain`, and `prompt_b` would stop at `02_embed`, after its extraction. The
command line has no option for copy mode, which is not affected.

The existing tests missed this because their variant owns one stage with a
`parameters` store.

## Acceptance Criteria

- [x] A link-mode variant that owns two stages with `parameters` stores completes.
- [x] Every owned stage has a real `parameters.yml`; stages the variant does not own keep links.
- [x] A change to the primary's `parameters.yml` reaches the variant when its folder is rebuilt, and marks it out of date.
- [x] Rerunning a variant does not mark it out of date only because Save reformatted its `parameters.yml`.
- [x] Primary files are byte-identical after the run.

## Implementation Notes

Copy the file for owned stages when the folder is built. This changes the layout
in CIP-002F ("`_data/<other>/parameters.yml` links"), so the CIP and one
assertion in `test_earlier_stage_change_owns_more` change with it. Loosening the
guard instead would let a variant write to the primary's parameters.

## Related

- CIP: 002F (steps 2 and 3)
- PRs: #160 (folder builder), #162 (Save refuses links)

## Progress Updates

### 2026-12-25

Task created. Found by running a synthetic five-branch copy of
dods-pub-dialogue, and reproduced on a three-stage study.

Fixed. `build_variant_folder` copies `parameters.yml` for every owned stage in
both modes, and refreshes the copy from the primary on each build. Freshness
compares the primary file unless the variant's copy was edited to hold other
values. Tests are in `tests/test_cip002f_two_owned_stages.py`; the assertion in
`test_earlier_stage_change_owns_more` changed because the layout did. CIP-002F
"Folder contents" is updated.
