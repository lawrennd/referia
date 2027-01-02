---
id: "2027-01-01_yaml-examples-name-python-only-functions"
title: "YAML examples name functions that only Python can call"
category: "documentation"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
owner: "Neil Lawrence"
dependencies: []
related_cips: ["0028"]
tags:
- backlog
- documentation
- compute
- llm
- pdf
---

# Task: YAML examples name functions that only Python can call

## Description

The docs and examples tell readers to write `function: llm_pdf_review`,
`pdf_extract_text`, `pdf_extract_comments` or `llm_custom_query` in YAML. Since CIP-0028
Wave 3, YAML can call only functions from lynguine and vongole, and none of these is among
them.

Someone who copies an example gets a review that loads. Pressing the button then shows
"Populate failed. See server log." Called from Python, the error is:

```
ValueError: Function 'pdf_extract_text' is not available under compute_profile='restricted'
```

Setting `compute_profile: unrestricted` does not help.

Other faults in the same files:

- `docs/llm_pdf_review.md` suggests reviewing a long chapter in sections by passing
  `start_page` and `end_page` to `llm_pdf_review`. It has no such arguments. They are passed
  on to the LLM call.
- `examples/llm_integration_example.yml` says that `llm_summarise` and the other general
  functions cannot be called from YAML. vongole has since admitted them.
- Some examples name a function that YAML can call, but with arguments it does not take:
  `llm_chat` with `text` and `context`, `use_cache`, `fallback_function`, and
  `llm_complete` without `text`.
- Two examples ask for a Claude model. In YAML, every `llm_*` function sends its request to
  OpenAI.

## Acceptance Criteria

- [x] Every YAML example in these files names a function that YAML can call, with arguments
      it accepts:
  - `docs/llm_pdf_review.md` and `docs/llm_integration.md`
  - `examples/thesis_llm_review_example.yml` and `examples/llm_integration_example.yml`
  - `examples/YOUR_CONFIG_MIGRATION.md`
  - the docstrings of `llm_pdf_review` and `llm_custom_query`
- [x] `examples/thesis_llm_review_example.py` calls the Python functions directly
- [x] The advice on reviewing in sections uses a function that takes a page range
- [x] The files say that the `llm:` settings do not reach functions called from YAML
- [ ] Merged

## Implementation Notes

A script reads each PDF into a data file, and the buttons call `llm_complete`,
`llm_summarise` or `identity` on its columns.

### For Neil to decide: should vongole admit these functions?

Nothing here has been done. The documented workflow was one button that reads the PDF and
drafts a comment. The corrected one needs a script to be run first, and again when a PDF
changes. Admitting a PDF reader would bring the single step back.

| Option | For | Against |
|---|---|---|
| Leave as documented now | No new code. Each review shows which text was sent | Extra step, and the text can be out of date |
| Admit `pdf_extract_text` alone | `llm_complete` can use its result, so no LLM function is needed. Reading a file is easy to test and declare | Needs a rule for which folders it may read, as `document_segment` has with `root` |
| Admit `pdf_extract_comments` as well | Restores the annotations button | Runs the `pdfannots` program, which vongole would then depend on |
| Admit `llm_pdf_review` and `llm_custom_query` | Old configurations work unchanged | They use referia's `LLMManager`, which vongole cannot import, and mix reading files with paid calls |

Suggested: admit `pdf_extract_text`, perhaps in lynguine beside its other document readers,
and leave the two LLM functions in Python. It would need its own CIP in that repository.

### Left for other work

- `docs/usage/compute.rst` still lists `pdf_extract_comments` and others as functions that a
  configuration can use: see `2026-10-18_align-compute-docs-vongole-intent`.
- What `budget_per_run` covers, and the cost tracker: see CIP-0038.
- The cost estimates in these files have not been checked.

## Related

- CIP: 0028
- Backlog: `2026-10-18_align-compute-docs-vongole-intent`, which covers how the docs describe
  the three packages
- Backlog: `2027-01-01_pdf-extract-text-ignores-pages`, where this was found

## Progress Updates

### 2027-01-01

Task created. Confirmed by listing the functions YAML can call and by pressing a documented
button in the web reviewer.

Corrected on branch `docs-yaml-callable-functions`. Every YAML example in the files above was
run with a stand-in for the OpenAI client, which rejects arguments that the real one does
not take. `examples/thesis_llm_review_example.yml` was also loaded in the web reviewer, with
text read from real PDFs, and each of its buttons was pressed.
`tests/test_documented_yaml_functions.py` fails if an example names a function that YAML
cannot call.

A button fills only an empty field, and shows "Populated" even when it leaves a filled one
alone. The guides now say to clear the field first. The message itself has not been changed.
