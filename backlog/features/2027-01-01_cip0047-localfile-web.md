---
id: "2027-01-01_cip0047-localfile-web"
title: "Show localfile entries on web pages"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0047"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0047-file-types"]
tags:
- backlog
- documents
- web
- localfile
---

# Task: Show localfile entries on web pages

## Description

Add the `localfile` setting to the document panel and the inline list, and treat `localdocx`,
`localvideo` and `localipynb` as `localfile` entries. This task is step 2 of CIP-0047.

## Acceptance Criteria

- [x] `localfile` entries accept `directory`, `field`, `file`, `liquid`, `name`, `order` and `visible_if`, as `localpdf` does
- [x] Each file is shown in the panel or as a download link, as the table of types says
- [x] A download link has no frame, so opening its entry does not start a download
- [x] `localdocx`, `localvideo` and `localipynb` entries appear in the same way
- [x] `localdirectory` is logged as not supported on web pages
- [x] A missing file has a message that suits any type, and does not say "PDF not found"
- [x] Editing a field that an entry depends on refreshes the panel
- [x] The limits on which folders a file can come from are the same as for `localpdf`
- [x] It works in single-config mode, root-server mode and the inline list
- [x] A browser check shows that an image and a text file appear in the sandboxed frame, and that scripts still do not run
- [x] An MP4 either plays in the sandboxed frame or is offered as a download
- [x] Merged to `main`

## Implementation Notes

- The kinds are listed in `list_pdf_entries`, `pdf_entry_columns` and `get_record_document` in
  `web_review.py`, and in `_serve_record_document` in `routes.py`. Define them once.
- The MP4 player has not been tried in a sandboxed document. If it does not work, offer a download
  and record that in the CIP, rather than relaxing the sandbox.
- An entry's number is part of its address, so the older settings need their own kinds or a stable
  combined order.
- Check that `localfile` is inherited from a parent config as `localpdf` is.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.

### 2027-01-01 (done on the branch)

`localfile`, `localdocx`, `localvideo` and `localipynb` each have their own kind in the address, so
adding an entry to one does not renumber the others. The kinds are defined once, as
`DOCUMENT_KINDS` in `web_review.py`.

Checked in headless Chrome, using the app's own responses. PNG, text, Markdown, CSV, HTML and SVG
files appeared in the panel, and a Word file had a download link. Scripts in the HTML and SVG files
did not run. An MP4 did not load with the sandbox header, and played without it, so it is now a
download. Safari and Firefox were not tried.

The notebook opens every file when a field holds a list. The document panel says "File not found"
for such a field, as it already did for `localpdf`.

### 2027-01-01 (merged)

Merged in PR 234.
