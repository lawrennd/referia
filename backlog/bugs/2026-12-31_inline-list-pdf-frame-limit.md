---
id: "2026-12-31_inline-list-pdf-frame-limit"
title: "PDFs near the end of a long inline list open blank"
status: "Completed"
priority: "High"
created: "2026-12-31"
last_updated: "2027-01-01"
category: "bugs"
related_cips: ["0020"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- web
- documents
- pdf
---

# Bug: PDFs near the end of a long inline list open blank

## Description

An inline list writes one iframe per document per row, inside a closed
`<details>`. Chromium creates at most 1,000 frames on a page, closed or not. A
list of 270 rows with about five PDFs each needs 1,278, so every PDF after
number 1,000 opened blank and was never requested. `loading="lazy"` did not
help: 215 PDFs were requested on page load with every entry closed.

## Acceptance Criteria

- [x] A closed PDF entry creates no frame and requests nothing.
- [x] Opening an entry creates its frame, wherever the row is in the list.
- [x] Entries reopened after a record change still show their PDF.
- [x] Merged to `main`.

## Implementation Notes

The iframe is rendered inside a `<template>`, which the browser does not
instantiate. A `toggle` handler in `base.html` copies it out when the entry is
first opened. The frame stays once created, so closing and reopening keeps the
reading position.

## Related

- CIP: 0020

## Progress Updates

### 2026-12-31

Found and fixed on the branch `lazy-pdf-frames`.

### 2027-01-01

Merged to `main` in GitHub PR 221.
