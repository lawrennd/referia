---
id: "2026-12-27_cip0040-split-record-documents"
title: "Move PDF and URL lookup out of WebReviewer"
category: "infrastructure"
status: "Proposed"
priority: "Medium"
created: "2026-12-27"
last_updated: "2026-12-27"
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

- [ ] The functions take the frame, directory and index as arguments and store none of them
- [ ] After a reload, the next lookup reads the new data
- [ ] Public `WebReviewer` methods keep their signatures
- [ ] Path checks on served documents are unchanged
- [ ] No comment is lost
- [ ] The full test suite passes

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
