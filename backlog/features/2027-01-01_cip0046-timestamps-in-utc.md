---
id: "2027-01-01_cip0046-timestamps-in-utc"
title: "Write created and modified times in UTC"
status: "Completed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0046"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- dates
- provenance
- timestamps
---

# Task: Write created and modified times in UTC

## Description

When somebody changes a value, the reviewer stores `<field>_created` and `<field>_modified` in
local time, with no zone. The times in `run.yml` and in the row records are in UTC, so the two
cannot be compared directly. This task is step 4 of CIP-0046.

## Acceptance Criteria

- [x] `_created` and `_modified` are the time now in UTC, in `web_review.py`, `review.py` and `review_new.py`
- [x] They are never the run date, even when `--run-date` is given
- [x] The times still have no zone, so the columns keep their type, and files that are already stored still load
- [x] Values already stored are not changed
- [x] The documentation says that new values are in UTC, and that older ones are in local time

## Implementation Notes

All three reviewers use `pd.to_datetime("today")`. One shared function should replace it.

Check whether anything compares these columns with local time or shows them to a user, and list
what is found here before making the change.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.

Checked before the change: nothing compares these columns with local time. In referia, only the
three reviewers use them, to write them and to see whether `_created` is empty. `Interface` adds
them to the output columns, so they are stored and can be shown to a user wherever all columns are.

Done. The tests run with a clock far from UTC, and failed before the change.

The tests also found that a page overwrote `_created` at every change. That is fixed under
`2027-01-01_page-overwrites-created-time`.
