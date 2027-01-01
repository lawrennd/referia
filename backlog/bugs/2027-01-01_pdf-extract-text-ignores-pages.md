---
id: "2027-01-01_pdf-extract-text-ignores-pages"
title: "pdf_extract_text ignores its page range"
category: "bugs"
status: "Proposed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
dependencies: []
related_cips: []
tags:
- backlog
- pdf
- llm
---

# Task: pdf_extract_text ignores its page range

## Description

`pdf_extract_text` in `util/text.py` takes `start_page` and `end_page`, but always returns
the text of the whole PDF. It works out the range, then passes pdfminer an empty set of
page numbers, which pdfminer reads as every page.

`llm_custom_query` passes its page range to this function. A query about one chapter
therefore sends the model the whole document, up to `max_chars`. The answer may draw on
other chapters, and the call costs more than it should.

To reproduce, make a three-page PDF and ask for page 2. The text of all three is returned.

## Acceptance Criteria

- [ ] Asking for pages 2 to 2 of a three-page PDF returns only page 2
- [ ] `start_page` or `end_page` alone works, as the docstring says
- [ ] The tests read a real PDF. The current ones replace this function with a mock

## Implementation Notes

pdfminer takes a set of page numbers starting from 0. When `end_page` is not given, the
number of pages is needed, or the pages can be read one at a time.

Results already stored from a query with a page range were made from the whole document.

## Related

- Found by Ruff's `F841` in CIP-0041, step 5: the range was worked out and not used

## Progress Updates

### 2027-01-01

Task created.
