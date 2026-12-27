---
id: "2026-12-26_variant-llm-cache-relative-path"
title: "Second variant extract fails every row: relative LLM cache path after chdir"
class: 1
owner: "Neil D. Lawrence"
status: "Closed"
created: "2026-12-26"
last_updated: "2026-12-27"
incident_date: "2026-12-26"
spawned_cips: ["0033"]
spawned_backlog:
  - "2026-12-26_llm-cache-relative-path"
spawned_requirements: []
tags:
  - coe
  - llm
  - cache
  - variants
  - chdir
---

# CoE: Second variant extract fails every row on a relative LLM cache path

> **Correction of Error** (CIP-0016). CoEs are orthogonal to the WHY→WHAT→HOW→DO
> hierarchy. They examine where the hierarchy broke and produce items at the appropriate
> level to fix it. The CoE itself does not implement fixes — it produces outputs (CIPs,
> backlog tasks, requirements, tripwires) that are implemented separately.
>
> Blameless: focus on process, tooling, and design — not people.

## Summary

On 2026-12-26 the dods-pub-dialogue overnight `--all-variants` run finished
`prompt_b` and then started `prompt_c` in the same process. Every extract
row failed with `OperationalError: unable to open database file`. The LLM
manager had opened `diskcache.Cache('.llm_cache')` during `prompt_b`, when
the working directory was `_variants/prompt_b`. Populate for `prompt_c`
changed directory to `_variants/prompt_c`. Worker threads opened new SQLite
connections against the relative path, found no cache directory, and never
reached the provider. Recurrence prevention: resolve the cache directory to
an absolute path when the manager starts (CIP-0033), with a regression test
that changes directory and reads the cache from a new thread.

## Severity

**Class**: 1

- Class 0 — Internal only, easily reversible. No user-facing impact.
- Class 1 — Maintainer/contributor workflow impact (not yet externally impactful).
- Class 2+ — External impact: downstream users, deployed behaviour, customer/legal exposure.

**Blast radius**: Any `referia run` that opens the LLM cache in one working
directory and later populates from another, including `--all-variants` after
the first variant that makes an LLM call. A single-directory run is
unaffected. The overnight `prompt_c` extract wrote 12,172 empty rows and
stopped the remaining variants.

## Impact

`prompt_c` spent about 46 minutes failing 24,344 populate calls. Later
stages and `10_multiverse` gather did not run. `prompt_b`, `k60`, and
`k90` had already completed. The primary findings were unchanged. Recovery
needs a `prompt_c` rerun from `02_extract` after the cache path is stable.

## Timeline

- CIP-002B (2026-12-23) — pooled populate; `LLMManager` left with default
  relative `.llm_cache`
- CIP-002F — variant folders; populate chdirs into `_variants/<name>/`
- 2026-12-25 20:22Z — overnight `prompt_b` extract opens the LLM cache;
  `_variants/prompt_b/.llm_cache` is written
- 2026-12-26 00:01Z — `prompt_c` extract starts in the same pid 70725
- 2026-12-26 00:01:55Z — first `_extract_concern` failures; log shows
  `NoneType: None` (see sibling CoE)
- 2026-12-26 00:47Z — `prompt_c` stops on extract checks
- 2026-12-26 morning — saved CLI stdout shows
  `OperationalError: unable to open database file` on every batch
- 2026-12-26 — reproduction: relative cache, chdir, worker-thread `get`
  raises the same `OperationalError`

## Evidence / metrics

- CLI: 488 batches, each `50 failed: OperationalError: unable to open database file`
- `lynguine.log`: last OpenAI HTTP at 2026-12-26 00:00:57 (`prompt_b`);
  `prompt_c` extract has no provider calls
- `_variants/prompt_b/.llm_cache/cache.db` mtime 2026-12-25 23:39
- `_variants/prompt_c/.llm_cache` absent overnight; created 2026-12-26 08:26
  by a later diagnostic process
- Diskcache `Cache.__init__` stores the directory string without `abspath`

## What happened

The second extract variant in one process failed every row on SQLite
cache open, because the cache path was still relative to the first
variant's directory.

## Incident questions

### Detection

1. **When did you learn there was impact?**
   - 2026-12-26 morning, when the overnight run status showed `prompt_c`
     failed in `02_extract`.
2. **How did you learn there was impact?**
   - Run status and extract parquet with empty concern fields. The real
     exception arrived later, from saved CLI `--verbose` stdout.
3. **How can we reduce the time-to-detect in half?**
   - Log the stored populate exception (CIP-0034) so `lynguine.log` names
     `OperationalError` on the first failed row.

### Diagnosis

4. **What was the underlying cause of the impact?**
   - Relative LLM cache path plus process-wide manager plus variant `chdir`.
5. **Was an internal activity underway during the incident?**
   - Yes. CIP-0003 full-corpus variant runs.
6. **How can we reduce the time-to-diagnose in half?**
   - CIP-0034 diagnostics, and a cache-open log line that prints the
     absolute path.

### Mitigation

7. **When did impact return to pre-incident levels (or when will it)?**
   - After CIP-0033 lands and `prompt_c` is rerun from `02_extract`.
8. **How does the owner know the system/process is properly restored?**
   - Regression test green; a two-variant extract in one process reaches
     the provider on the second variant; `prompt_c` extract writes
     `n_concerns`.
9. **How did you determine where and how to mitigate?**
   - CLI causes, cache directory mtimes, diskcache source, and a chdir
     reproduction.
10. **How can we reduce the time-to-mitigate in half?**
    - Treat relative filesystem paths as unsafe across any referia `chdir`.

## 5 Whys

1. **Why** did every `prompt_c` extract row fail?
   - Because each populate call raised `OperationalError: unable to open database file`.
2. **Why** could SQLite not open the database file?
   - Because the worker thread resolved `.llm_cache/cache.db` under
     `_variants/prompt_c`, where that directory did not exist.
3. **Why** was the path relative to `prompt_c`?
   - Because diskcache kept the relative directory from manager
     construction, and populate had changed cwd to the `prompt_c` folder.
4. **Why** was the manager constructed against `prompt_b`?
   - Because `get_llm_manager()` is a process singleton, and the first
     LLM call of the overnight job's extract variants happened during
     `prompt_b`.
5. **Why** was a relative cache path accepted?
   - Because CIP-002B treated diskcache as thread-safe and did not
     require an absolute cache directory, and CIP-002F chdir was not
     checked against that relative path.

## Traceability artifacts missing or incorrect

- No CIP required an absolute LLM cache path
- CIP-002B backlog noted diskcache thread safety and did not mention cwd
- CIP-0034 sibling: the log hid the `OperationalError`

## Follow-up outputs

### Backlog tasks

- [x] Absolutise the LLM cache directory — owner: Neil D. Lawrence —
      `backlog/bugs/2026-12-26_llm-cache-relative-path.md`

### CIPs

- [x] CIP-0033: Keep the LLM cache path stable across directory changes

### Requirements

- None

### Validation tripwires

- [x] Unit test: relative cache, chdir, worker-thread read succeeds

## Checklist

- [x] Severity class assigned
- [x] Single-threaded owner named
- [x] Summary written (stand-alone)
- [x] Impact documented
- [x] Timeline documented
- [x] Incident questions answered
- [x] 5 Whys completed
- [x] Missing/incorrect traceability artifacts identified
- [x] Follow-up outputs listed with owners (and created)
- [x] CoE status updated to Analysed once outputs are created
- [x] CoE status updated to Closed once outputs are implemented
      Closed 2026-12-27. An offline run of two folders in one process, with
      pooled workers and a stubbed provider, reached the provider on every row
      of both. With the fix undone, every row of the second folder failed with
      the original `OperationalError`. The study's own `prompt_c` rerun is not
      recorded here.
