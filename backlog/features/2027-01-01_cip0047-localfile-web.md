---
id: "2027-01-01_cip0047-localfile-web"
title: "Show localfile entries on web pages"
status: "Proposed"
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

- [ ] `localfile` entries accept `directory`, `field`, `file`, `liquid`, `name`, `order` and `visible_if`, as `localpdf` does
- [ ] Each file is shown in the panel or as a download link, as the table of types says
- [ ] A download link has no frame, so opening its entry does not start a download
- [ ] `localdocx`, `localvideo` and `localipynb` entries appear in the same way
- [ ] `localdirectory` is logged as not supported on web pages
- [ ] A missing file, and a file that is not really a PDF, each have a clear message that suits any type
- [ ] Editing a field that an entry depends on refreshes the panel
- [ ] The limits on which folders a file can come from are the same as for `localpdf`
- [ ] It works in single-config mode, root-server mode and the inline list
- [ ] A browser check shows that an image, a text file and an MP4 appear in the sandboxed frame, and that scripts still do not run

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
