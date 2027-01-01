---
id: "2027-01-01_series-entries-lose-columns"
title: "Gathering a series into entries drops plainly named columns"
status: "Completed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "bugs"
related_cips: []
github_prs: [254]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- bug
- data
---

# Task: Keep every column when a series is gathered into entries

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

With `series: true`, `CustomDataFrame._finalize_df` gathers the rows that share an index
into a list called `entries`, and renames each column to its variable name. It copies the
value to the new name and then deletes the old one. When the two names are the same, as
for a column called `mark`, that deletes the value. `Mark Given` is kept, as `markGiven`.

No error or warning is given. The code dates from 2022.

## Acceptance Criteria

- [x] A column whose name is already a variable name is kept
- [x] A column that needs renaming is still renamed
- [x] The index column is still left out of the entries
- [x] A test fails before the fix

## Progress Updates

### 2027-01-01

Task created. Found by a test written for CIP-0041.

### 2027-01-01 (implementation)

Fixed. A mapping that swaps two column names lost a value in the same way, and is fixed
too. Full suite: 3,326 passed. Waiting on a PR and CI.

### 2027-01-01 (merged)

PR 254 is merged.
