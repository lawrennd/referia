---
id: "2026-12-26_llm-cache-relative-path"
title: "LLM cache uses a relative path, so a later variant chdir fails every row with OperationalError"
status: "Completed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
category: "bugs"
related_cips: ["0033"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- llm
- cache
- variants
- chdir
---

# Task: Absolutise the LLM cache directory

## Description

`LLMManager` opens `diskcache.Cache('.llm_cache')`. Diskcache keeps that
relative path. Variant populate changes cwd into `_variants/<name>/`.
After the first variant opens the cache, a later variant's worker threads
open SQLite against the new directory. On 2026-12-26, dods-pub-dialogue
`prompt_c` failed all 24,344 extract rows with
`OperationalError: unable to open database file`.

CIP-0033 resolves `cache_dir` with `abspath` at manager construction.

## Acceptance Criteria

- [x] `LLMManager` stores an absolute cache directory
- [x] After opening a relative cache in folder A, a chdir to folder B
      and a worker-thread `cache.get` succeed
- [x] Existing LLM tests that pass an absolute `cache_dir` still pass

## Implementation Notes

- Expand user and vars, then `os.path.abspath`, before `diskcache.Cache`
- Do not move all variants onto one study-root cache in this task

## Related

- CIP: 0033
- CoE: `2026-12-26_variant-llm-cache-relative-path`
- Observed on: dods-pub-dialogue `prompt_c` `02_extract`, 2026-12-26

## Progress Updates

### 2026-12-26

Task created from the overnight `prompt_c` failure. CIP-0033 accepted.

The new regression test failed on the relative cache path, then passed
after `LLMManager` resolved `cache_dir` with `abspath`. Related LLM
tests passed. Status Completed. CIP-0033 is Implemented, awaiting
verification before Close.
