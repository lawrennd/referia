---
id: "2027-01-01_cip0047-localfile-docs"
title: "Document localfile and how to move to it"
status: "Proposed"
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

- [ ] The README describes `localfile` and `localpdf`, next to `editpdf`, with an example
- [ ] The documentation says how each type is shown, and that scripts, forms and links that open a new tab do not work in HTML documents
- [ ] It says how to move an entry from `localpdf`, and that an older referia ignores `localfile`
- [ ] It names the release in which `localpdf` will refuse other files

## Implementation Notes

Examples must be generic. Do not take them from real reviews.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.
