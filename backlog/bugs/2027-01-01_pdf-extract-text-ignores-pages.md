---
id: "2027-01-01_pdf-extract-text-ignores-pages"
title: "pdf_extract_text ignores its page range"
category: "bugs"
status: "Completed"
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

- [x] Asking for pages 2 to 2 of a three-page PDF returns only page 2
- [x] `start_page` or `end_page` alone works, as the docstring says
- [x] The tests read a real PDF. The current ones replace this function with a mock

## Implementation Notes

pdfminer takes a set of page numbers starting from 0. When `end_page` is not given, the
number of pages is needed, or the pages can be read one at a time.

Results already stored from a query with a page range were made from the whole document.

## Related

- Found by Ruff's `F841` in CIP-0041, step 5: the range was worked out and not used

## Progress Updates

### 2027-01-01

Task created.

Fixed on branch `pdf-extract-page-range`:

- `pdf_extract_text` passes pdfminer the pages asked for. An empty page number (`None`, NaN
  or `""`) counts as not given, and floats and numeric strings work, as review data holds
  them.
- A range with no pages in the file gives a warning and no text. It does not fall back to the
  whole document. `llm_custom_query` then says which range it tried, and does not call the
  model.
- `tests/test_pdf_extract_text.py` makes a three-page PDF and reads it. 19 of its 20 tests
  failed before the fix.

Page numbers count from the first page of the file. The example in the `llm_custom_query`
docstring gave a chapter's first page in the thesis (`Chapter1FP`) with a PDF of that chapter
alone. That only worked because the range was ignored, and would now find no pages for a
later chapter, so the example uses the whole thesis. Callers that copied it need the same
change.

Other callers: `llm_pdf_review` gives no range, so it is unchanged. Neither it,
`llm_custom_query` nor `pdf_extract_text` can be named in YAML since CIP-0028, only called
from Python.

Stored results:

- The LLM cache key includes the extracted text, so an answer made from the whole document is
  not reused for a page range, unless both send the same text. Checked with a real cache.
- lynguine's input memo does not see the document text, but it is kept in memory only, so it
  ends with the session.
- An answer already saved in a review field stays until it is refreshed. Those made with a
  page range before this fix came from the whole document, up to `max_chars`.
