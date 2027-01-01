---
id: "2027-01-01_cip0047-localpdf-warning"
title: "Warn when localpdf names a file that is not a PDF"
status: "Completed"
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

- [x] The panel shows a short message on a `localpdf` entry whose file is not a PDF, and names `localfile`
- [x] The log has the same message, once for each entry and not on every page view
- [x] The file is still shown, by the rules in the table of types
- [x] `referia check` warns about a `localpdf` entry with a fixed `file:` that does not end in `.pdf`
- [x] The warning does not make `referia check` fail
- [x] PDFs, and records with no file, give no warning
- [x] Merged to `main`

## Implementation Notes

- `referia check` has a `warnings` list for each config, which does not affect whether it passes.
- `localpdf` can be a single entry or a list.
- The warning must not come before `localfile` works on web pages, because it tells people to use it.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.

### 2027-01-01 (done on the branch)

The warning goes by the file's name, because listing documents must not read them. A `.pdf` file
with other contents already has its own message when it is opened.

The log has one line for each entry while the page's data is loaded, whichever record is shown.
`localdocx` and the other older settings give no warning. The notebook does not warn.

The table of types moved from `referia/web` to `referia/util`, so that `referia check` does not
load the web server.

### 2027-01-01 (merged)

Merged in PR 234.
