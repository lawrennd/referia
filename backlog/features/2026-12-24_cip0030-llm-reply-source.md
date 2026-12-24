---
id: "2026-12-24_cip0030-llm-reply-source"
title: "LLM functions return reply source and model version with the text"
category: "features"
status: "Ready"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0030"
---

# Task: LLM functions return reply source and model version with the text

## Description

At present a cache hit in `referia/util/llm.py` returns only the reply text,
so the caller cannot tell a cached reply from a new one. The provider's exact
model version is not passed back either. Run records (CIP-0030 Part 1) need
both.

Return the text together with `reply_source` (`new` or `cache`) and the model
version the provider reports, and pass both through the LLM compute functions
to the runner.

## Acceptance Criteria

- [ ] A new reply reports `reply_source: new` and the provider's model version.
- [ ] A cached reply reports `reply_source: cache` and the model version stored with it.
- [ ] Cache entries written before this change report the model version as `unknown`.
- [ ] Existing callers that use only the text still work.
- [ ] Tests use a stub provider; no test makes a network call.

## Implementation Notes

Prefer a small result object over a tuple, so later fields can be added
without changing every caller. `reparsed` is set by migration scripts, not
here (CIP-0030 open question 3).

## Related

- CIP: 0030 (Part 1, "What the LLM functions must return")

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.
