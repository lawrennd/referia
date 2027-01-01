---
id: "2026-12-27_cip0040-split-record-documents"
title: "Move PDF and URL lookup out of WebReviewer"
category: "infrastructure"
status: "Completed"
priority: "Medium"
created: "2026-12-27"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-27_cip0040-move-check"
related_cips:
  - "0040"
---

# Task: Move PDF and URL lookup out of WebReviewer

## Description

Create `assess/record_documents.py` with functions for local, edited and redacted
PDFs and URL entries. `WebReviewer` keeps its public methods as wrappers
(CIP-0040, step 5).

## Acceptance Criteria

- [x] The functions take the frame, directory and index as arguments and store none of them
- [x] After a reload, the next lookup reads the new data
- [x] Public `WebReviewer` methods keep their signatures
- [x] Path checks on served documents are unchanged
- [x] No comment is lost
- [x] The full test suite passes

## Implementation Notes

This step changes signatures, so the syntax-tree check does not apply.

`load_flows` rebinds `WebReviewer._data`. Do not keep a reference to it.
`_pdf_page_count` is patched on `web_review` in `tests/test_web_reviewer.py`; move
those patches with it. `_system` is also used by document generation, which stays.

## Related

- CIP: 0040 (step 5)
- Prepares for CIP-0035 and CIP-0037

## Progress Updates

### 2026-12-27

Task created with Proposed status.

### 2027-01-01

Added `assess/record_documents.py`. `fetch_record_document`, added after this task was
written, moved too.

The index is read only for `editpdf` and `redactpdf`, whose file names include it. With no
record chosen, `get_index` chooses one and runs its computes, so reading it on every lookup
would have changed what opening a page does.

The functions are given the index, but `get_value` and the frame's view functions still
read the frame's current record. CIP-0035 changes that.
