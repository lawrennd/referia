---
id: "2027-01-01_cip0046-timestamps-in-utc"
title: "Write created and modified times in UTC"
status: "Proposed"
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

- [ ] `_created` and `_modified` are the time now in UTC, in `web_review.py`, `review.py` and `review_new.py`
- [ ] They are never the run date, even when `--run-date` is given
- [ ] The columns keep their type, `datetime64[ns]` with no zone, so files that are already stored still load
- [ ] Values already stored are not changed
- [ ] The documentation says that new values are in UTC, and that older ones are in local time

## Implementation Notes

All three reviewers use `pd.to_datetime("today")`. One shared function should replace it.

Check whether anything compares these columns with local time or shows them to a user, and list
what is found here before making the change.

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Task created with Proposed status.
