---
id: "2027-01-01_cip0047-localfile-docs"
title: "Document localfile and how to move to it"
status: "Completed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0047"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0047-localfile-web", "2027-01-01_cip0047-localfile-notebook", "2027-01-01_cip0047-localpdf-warning"]
tags:
- backlog
- documents
- documentation
- localfile
---

# Task: Document localfile and how to move to it

## Description

Neither `localpdf` nor the similar settings are described in the README or `docs/usage`. Describe
`localfile`, and say how to move a config to it. This task is step 5 of CIP-0047.

## Acceptance Criteria

- [x] The README describes `localfile` and `localpdf`, next to `editpdf`, with an example
- [x] The documentation says how each type is shown, and that scripts, forms and links that open a new tab do not work in HTML documents
- [x] It says how to move an entry from `localpdf`, and that an older referia ignores `localfile`
- [x] It says that a later release will refuse other files in `localpdf` (which release is for the refusal task to decide)
- [x] Merged to `main`

## Implementation Notes

Examples must be generic. Do not take them from real reviews.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.

### 2027-01-01 (done on the branch)

Added `docs/usage/local_documents.rst`, and `localfile` and `localpdf` sections in the README. The
release that will refuse other files has not been chosen, so the documentation says "a later
release".

### 2027-01-01 (merged)

Merged in PR 234.

### 2027-01-01 (correction)

PR 233 added `fetch:` to `localpdf` only. The guide said to change nothing else when moving an entry,
which would have lost the fetch. It now describes `fetch` and says to leave those entries where they
are.
