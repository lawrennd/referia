---
id: "2027-01-01_web-fetch-missing-pdf-on-open"
title: "Show a box for a PDF that is not on disk, and fetch it when opened"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0020"]
owner: "Neil D. Lawrence"
dependencies: ["2026-12-31_inline-list-pdf-frame-limit"]
tags:
- backlog
- web
- documents
- pdf
---

# Task: Show a box for a PDF that is not on disk, and fetch it when opened

## Description

An inline list leaves out a `localpdf` entry whose file is not on disk. A
reviewer comparing papers then sees boxes for some of a row's PDFs and not
others, with nothing to say why. Downloading every file first is wasteful in a
list of 1,500 rows. After a batch populate that downloads files, the boxes did
not appear until the page was reloaded.

## Acceptance Criteria

- [x] A `localpdf` view with a `fetch:` block shows a box whenever its record names a file.
- [x] Opening the box fetches that file only, then shows it. A closed box requests nothing.
- [x] A failed fetch gives its reason in the box, with a button to try again.
- [x] A batch populate redraws the boxes of its rows, but not one being read.
- [x] A view without `fetch:` behaves as before.
- [x] Merged to `main`.

## Implementation Notes

`fetch:` is a compute entry, so the study decides how a file is fetched and
referia makes no request of its own:

```yaml
localpdf:
  - field: pdf_file
    directory: files/pdf
    name: PDF
    fetch:
      function: fetch_pdf
      field: [pdf_problem]
      row_args: {url: pdf_url, pdf_file: pdf_file}
```

The function saves the file where the view looks for it. Success is judged by
the file being there. Its result is not written to the record, so opening a
box leaves no unsaved change; any text it returns is shown as the reason for a
failure. The fetch is a POST, so that a link or a page load cannot start one.

## Related

- CIP: 0020

## Progress Updates

### 2027-01-01

Implemented on the branch `pdf-fetch-on-open`.

Merged to `main` in GitHub PR 233.
