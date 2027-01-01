---
id: "2027-01-01_guides-describe-what-does-not-work"
title: "The README and guides describe things that do not work"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "documentation"
related_cips: ["0006", "0028", "0038"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- documentation
- release
---

# Task: Correct the README and guides before 0.2.0

## Description

Found while writing the 0.2.0 release notes. The README is also the package's page on PyPI.

- The README imports `Reviewer` from `referia`, which fails.
- The installation guide prints `referia.__version__`, which does not exist.
- The quick start, compute and configuration guides use settings that do not exist, such as
  `type: file` and `preprocessor:`, and the function `convert_datetime`.
- The PDF review guide and its three examples use `llm_pdf_review`, `pdf_extract_text` and
  `pdf_extract_comments`. Configurations cannot call these since CIP-0028.
- The LLM guide says that the `llm:` section sets the provider, model, cache and budget for a
  configuration. It is ignored, because those calls use vongole's own OpenAI client. Somebody could
  rely on a `budget_per_run` that does nothing.

## Acceptance Criteria

- [x] The README and installation guide examples run
- [x] The quick start is a complete review that loads and can be served
- [x] The PDF guide works with functions in `_compute/`
- [x] The LLM guide says which settings apply to a configuration, and that there is no spending limit
- [x] A test loads the complete configurations, and checks the functions that guides and examples name
- [ ] The three old examples (`thesis_llm_review_example.yml` and `.py`, `YOUR_CONFIG_MIGRATION.md`),
      now marked out of date, are removed or rewritten
- [ ] `docs/usage/assessment.rst` is rewritten or removed. It describes a `Review` class and functions
      such as `score_reviews` that do not exist

## Related

- CIP-0038: says that the guides should explain what the budget does not cover
- `2026-10-18_align-compute-docs-vongole-intent`
