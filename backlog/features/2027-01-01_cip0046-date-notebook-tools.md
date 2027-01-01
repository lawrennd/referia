---
id: "2027-01-01_cip0046-date-notebook-tools"
title: "Give the notebook tools a date"
status: "Completed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0046"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0046-date-each-run"]
tags:
- backlog
- dates
- notebooks
---

# Task: Give the notebook tools a date

## Description

`referia.data.Data` and `referia.display.Scorer` load a flow without a date, so a flow that uses
`run_date` does not load in a notebook. This task is step 3 of CIP-0046.

## Acceptance Criteria

- [x] Both supply today's UTC date when they load a flow
- [x] Both take an optional `run_date`, to work with an earlier date
- [x] A flow that sets its own `run_date` keeps it
- [x] `Scorer` ignores the date when it is given data that is already loaded, and its docstring says so

## Implementation Notes

Use the function for the date from the first task. These tools write no `run.yml`, so there is
nothing to record. The optional argument is not in the CIP, which says only that the tools supply
the date; it is the equivalent of `--run-date`.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.

Done.
