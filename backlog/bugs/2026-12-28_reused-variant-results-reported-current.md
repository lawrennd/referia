---
id: "2026-12-28_reused-variant-results-reported-current"
title: "A variant that reuses another variant's results stays \"current\" after they change"
status: "Completed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-30"
category: "bugs"
related_cips: ["002F", "0045"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- variants
- freshness
---

# Task: Do not report a variant as current when results it reuses have changed

## Description

A variant can reuse another variant's results through symbolic links made by hand, for
example to avoid paying for the same extraction twice. If the other variant's stage is then
rerun, the variant that reuses it is still reported as `current`.

`_shared_inputs` in `referia/assess/variants.py` compares a variant only with the primary
run, and leaves out any store the variant owns. A linked store counts as owned, so nothing
records what the next stage read from it.

**Reproduced on 2026-12-28** with a synthetic study of two stages and two variants. The second
variant linked to the first one's stage 1 results.

| After rerunning stage 1 in the first variant | Reported | Should be |
|---|---|---|
| First variant | `out_of_date` | `out_of_date` |
| Second variant, whose stage 2 read the old results | `current` | `out_of_date` |

The linked results are not damaged: the runner refuses to write through the link. Only the
reported state is wrong, but it is what people use to decide whether to rerun.

## Acceptance Criteria

- [x] When a linked stage is rerun in its source variant, stages that read it are reported `out_of_date`, and the reason names the source variant
- [x] A chain of links (one variant reusing another that reuses a third) is followed to the end
- [x] If the source variant is itself out of date, the variant that reuses it is not `current`
- [x] A record made before this fix, with no hash for the linked store, is not reported `current` if the store has changed since that run, or if that cannot be established
- [x] A broken link, or one leading outside the study, is reported and does not stop the listing
- [x] `referia variants` text and JSON output, and the web listing, agree
- [x] Variants without such links report the same state as before
- [x] The two-variant case above is a test, and it fails without the fix

## Implementation Notes

- Find reuse by resolving each owned stage's stores. A path that leads into another folder
  under `variants/` is reused.
- Record the hash of each reused store a stage reads, as is done for inherited stores.
  `_changed_inputs` and `_modified_since_run` already handle a record that lacks an input.
- Hash each file once per listing, as `variant_freshness` does now. These stores can be large.

Declaring reuse in the variants file (`reuse:`) is a new feature proposed in CIP-0045, and is
not part of this task. The links people already have need correct reporting either way.

## Related

- CIP: 002F
- CIP-0045 (Proposed), step 1, describes this fault. If that CIP is accepted first, this task
  covers the freshness part of that step.

## Progress Updates

### 2026-12-28

Found while drafting CIP-0045.

### 2026-12-30

Fixed as step 1 of CIP-0045, which was accepted on this date. Stages whose results are links
into another variant are now judged by that variant, and what the next stage reads from them
is hashed and compared with it. Tests are in `tests/test_cip0045_reused_results.py`.

A read-only listing of `dods-pub-dialogue` names the source of the reused stages in all six
variants that have such links. Every variant there is still `current`.
