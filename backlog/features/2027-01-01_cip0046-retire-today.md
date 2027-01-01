---
id: "2027-01-01_cip0046-retire-today"
title: "Point out each use of `today`, and give its replacement"
status: "Proposed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0046"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0046-date-each-run", "2027-01-01_cip0046-date-web-pages"]
tags:
- backlog
- dates
- check
- documentation
---

# Task: Point out each use of `today`, and give its replacement

## Description

lynguine will remove its compute function `today` in a later release, and referia will not add its
own. Authors need to know which flows use it and what to write instead. This task is step 5 of
CIP-0046.

## Acceptance Criteria

- [ ] `referia check` names each use of `today`, in main computes and in the `compute:` of a store, and gives the replacement
- [ ] It says separately when the format includes a time, because a run date has none
- [ ] It is a notice, so a flow that uses `today` still passes the check
- [ ] `examples/overview_inline_list` uses `run_date`, and its Today view works as before
- [ ] `docs/usage` explains `run_date`, `--run-date`, UTC, and where timestamps come from

## Implementation Notes

`lynguine.assess.policy` can list the compute functions that a flow names. Use it rather than
searching the flow again, if it covers both places.

The replacement inside a store is `render_liquid` with `"{{ run_date }}"` in its `args`. Main
computes read `run_date` through `row_args`. Test the text of both replacements by running them.

This has to be in a referia release before lynguine removes `today`.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.
