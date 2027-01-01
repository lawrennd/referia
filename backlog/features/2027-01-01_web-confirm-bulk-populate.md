---
id: "2027-01-01_web-confirm-bulk-populate"
title: "Ask before a populate-all uses an outside service or replaces results on many rows"
status: "In Progress"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0021"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- web
- populate
---

# Task: Ask before a populate-all uses an outside service or replaces results on many rows

## Description

One click on a "... all" button starts work on every row that matches the
filters. With no filter that can be thousands of downloads or paid calls, and
nothing says so first. The pipeline's Run button already shows what it will do;
populate-all does not.

## Acceptance Criteria

- [x] A populate-all on more rows than one batch asks first when the work has an external effect, has an effect that is not known, or replaces results.
- [x] The question gives the number of rows that would run, worked out when the button is pressed, and says if no filter is set.
- [x] Local work, single rows and runs of one batch or less are not asked about.
- [x] The server asks, so a page opened earlier cannot skip the question.
- [x] It is asked once: later batches, Pause and Resume carry the answer. It is asked again if more rows come into view than were agreed to.
- [x] A study can turn it off, always ask, or add its own words.
- [ ] Merged to `main`.

## Implementation Notes

`populate_all_question` in `referia/assess/runner.py` decides. It reads whole
columns: visiting each row, as `plan_populate_button` does, would take longer
than a batch on a long list.

```yaml
- type: PopulateButton
  args:
    description: Fetch PDFs
    confirm: Downloads up to 3 PDFs for each row.   # or true, or false
```

- Without `confirm`, the rule above applies.
- A text is shown with the question, and is itself a reason to ask.
- `true` asks for two rows or more. `false` never asks.

Ten built-in functions declare no effect but are local. They are listed in
`LOCAL_BUILTIN_FUNCTIONS`, and a test fails if another is added without either
an effect or an entry there.

referia knows the rows, not the cost: it cannot say how many files or how much
money. "Select all filtered" checkboxes are not covered. They call no service,
and can be undone until the page is saved.

## Related

- CIP: 0021
- REQ-001F (proposed): someone allowed to make paid calls should see how many a run will make before it starts

## Progress Updates

### 2027-01-01

Implemented on the branch `confirm-bulk-populate`.
