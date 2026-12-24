---
id: "2026-12-23_cip002b-thread-safe-llm-manager"
title: "Thread-safe LLMManager client creation and CostTracker logging"
status: "Completed"
priority: "High"
category: "features"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002B"
---

# Task: Thread-safe LLMManager client creation and CostTracker logging

## Description

Pooled populate calls (CIP-002B) can reach `referia/util/llm.py` from several
threads at once. Guard `LLMManager.get_client` creation with a
`threading.Lock` (double-checked), and guard `CostTracker.log_call` and the
budget checks with a lock so totals are not lost and the budget cannot be
overshot by a race between check and log. `diskcache.Cache` is already
thread- and process-safe and needs no change.

## Acceptance Criteria

- [x] Concurrent `get_client` calls construct one client per configuration.
- [x] N concurrent `log_call`s produce exactly N records and the correct total cost.
- [x] A budget check and its subsequent log are atomic with respect to other threads.
- [x] Existing `referia/util/llm.py` tests pass unchanged.

## Related

- CIP: 002B

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002B was accepted.

Implemented in `referia/util/llm.py` with `tests/test_llm_thread_safety.py`
(six tests; the client, cost and budget tests fail on the unlocked code).
Marked Completed. `LLMManager.embed` still builds a fresh `OpenAI` client per
call; that is outside this task.
