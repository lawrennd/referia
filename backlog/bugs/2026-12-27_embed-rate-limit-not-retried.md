---
id: "2026-12-27_embed-rate-limit-not-retried"
title: "Embedding calls fail the row on a rate limit instead of waiting"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["0015", "0034"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- llm
- embed
- populate
---

# Task: Retry embedding calls on a rate limit

## Description

`LLMManager.call` retries chat completions, but `LLMManager.embed` called
`embeddings.create` with no retry of its own. A tokens-per-minute rate limit
(HTTP 429) that outlasted the OpenAI client's two quick retries failed the
populate row.

## Acceptance Criteria

- [x] Rate limits, timeouts and connection errors are retried with backoff.
- [x] The wait honours `Retry-After` and the provider's "try again in" hint, is
      never shorter than the backoff, and is at most 60 seconds.
- [x] An exhausted quota, which is also a 429, fails at once.
- [x] The original error is raised when the attempts run out.

## Implementation Notes

- A tokens-per-minute window lasts a minute, so embedding makes at least eight
  attempts even when `retry_attempts` is lower. The waits add up to about two
  minutes.
- The OpenAI client's own two retries still apply inside each attempt, so a call
  that keeps timing out can take much longer than that.

## Related

- CIP: 0015 (embedding compute), 0034 (reporting populate failures)

## Progress Updates

### 2026-12-27

Task created and completed with the fix and its tests.
