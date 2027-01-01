---
id: "2027-01-01_page-overwrites-created-time"
title: "Changing a value on a page overwrites when it was created"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "bugs"
related_cips: ["000B", "0046"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- web
- timestamps
- provenance
---

# Task: Changing a value on a page overwrites when it was created

## Description

`<field>_created` should be set once, when a field first gets a value. On a web page, every change
set it again, so it was always the same as `<field>_modified`.

`WebReviewer._value_updated` took the stored time from `get_value_column`, and then looked for a
column with that name. There is none, so it always found `_created` to be empty. The notebook
reviewers use the value itself, and are not affected.

Creation times that were overwritten cannot be recovered from the file. Earlier copies may be in a
study's snapshots or git history.

## Acceptance Criteria

- [x] Changing a value on a page keeps its `_created` time, and updates `_modified`
- [x] A field's first value still sets both

## Related

- CIP-0046

## Progress Updates

### 2027-01-01

Found by a test for CIP-0046's times in UTC. It has been so since web pages were added (CIP-000B).
Fixed.
