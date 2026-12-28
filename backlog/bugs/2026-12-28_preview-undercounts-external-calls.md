---
id: "2026-12-28_preview-undercounts-external-calls"
title: "A run preview can show no external calls when the run will make some"
status: "Proposed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "bugs"
related_cips: ["002D"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- run
- preview
- cost
---

# Task: Count every external call in a run preview, and say when it is not known

## Description

`referia run --dry-run` and the run page mark buttons that make external calls, and count
their rows. People use this to decide whether a run will cost money. The count comes from
`populate_compute_effects` in `referia/assess/runner.py`, which misses two cases.

1. **Functions passed as arguments.** Only a step's `function` is looked at, not its
   `function_args`. `unregistered_compute_functions`, just above it, does look at both.
2. **Functions that declare no effect.** These add nothing, so they look the same as functions
   known to make no external calls. The only exception is a name starting with `llm_`.

**Reproduced on 2026-12-28** with the full compute registry:

| Step | Effects reported | Should be |
|---|---|---|
| `word_count`, given `llm_embed` in `function_args` | `pure` | `pure`, `external` |
| A function that declares no effect | none | unknown |

Of the 69 registered functions, 10 declare no effect. All 10 come from lynguine:
`audit_extract_anonymisation`, `document_segment`, `extract_form_fields`,
`extract_paper_frontmatter`, `extract_references`, `pdf_label_values`, `pdf_outline_ranges`,
`render_liquid`, `split_paragraph_units` and `today`. A text search of their source found no
model calls, so they are probably harmless, but referia cannot tell.

## Acceptance Criteria

- [ ] The effects of functions in `function_args` are included
- [ ] A function with no declared effect is reported as `unknown`, by name, in the text output, the JSON output and the run page
- [ ] A name starting with `llm_` and no declared effect is still counted as external
- [ ] A function name that is still an unexpanded template is reported as `unknown`
- [ ] Rows for buttons with unknown effects are counted separately, and not added to the external count
- [ ] `_raw_execute_may_be_external` treats unknown as possibly external
- [ ] Existing JSON fields keep their names and meaning
- [ ] Both cases in the table above are tests, and they fail without the fix

## Implementation Notes

- Collect the function names of a step in one helper, used by both `populate_compute_effects`
  and `unregistered_compute_functions`, so they cannot drift apart again.
- `test_external_effect_inspection_from_compute_registry` uses `render_liquid` as its example
  of a function with no external effect. That stays correct: it is unknown, not external.
- **Declaring the effects of the 10 functions is work for lynguine**, and needs a task there.
  Without it, previews of ordinary studies will list `render_liquid` and `today` as unknown.
  This task only reports unknowns. It does not ask for confirmation because of them, which
  would be a nuisance until lynguine declares its own.
- Functions called from inside Liquid templates are not covered here. Finding them is part of
  the lynguine work that vongole CIP-000F asks for.

## Related

- CIP: 002D
- CIP-0045 (Proposed), step 4, describes this fault. It would also ask for confirmation when a
  run includes unknown effects.

## Progress Updates

### 2026-12-28

Found while revising CIP-0038 and CIP-0045.
