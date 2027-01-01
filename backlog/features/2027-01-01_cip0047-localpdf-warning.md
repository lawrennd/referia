---
id: "2027-01-01_cip0047-localpdf-warning"
title: "Warn when localpdf names a file that is not a PDF"
status: "Proposed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0047"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0047-localfile-web"]
tags:
- backlog
- documents
- web
- localpdf
- check
---

# Task: Warn when localpdf names a file that is not a PDF

## Description

Files that are not PDFs still work under `localpdf`, but the user is told to move them to
`localfile`. This task is step 4 of CIP-0047.

## Acceptance Criteria

- [ ] The panel shows a short message on a `localpdf` entry whose file is not a PDF, and names `localfile`
- [ ] The log has the same message, once for each entry and not on every page view
- [ ] The file is still shown, by the rules in the table of types
- [ ] `referia check` warns about a `localpdf` entry with a fixed `file:` that does not end in `.pdf`
- [ ] The warning does not make `referia check` fail
- [ ] PDFs, and records with no file, give no warning

## Implementation Notes

- `referia check` has a `warnings` list for each config, which does not affect whether it passes.
- `localpdf` can be a single entry or a list.
- The warning must not come before `localfile` works on web pages, because it tells people to use it.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.
