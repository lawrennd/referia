---
id: "2026-08-13_dependabot-diskcache"
title: "Assess diskcache pickle deserialization alert (no upstream patch)"
status: "Completed"
priority: "Medium"
created: "2026-08-13"
last_updated: "2026-12-28"
category: "infrastructure"
related_cips: ["0006"]
owner: "lawrennd"
dependencies: []
tags:
- backlog
- security
- dependabot
- diskcache
- llm
- cip0006
---

# Task: Assess diskcache pickle deserialization alert (no upstream patch)

## Description

Dependabot alert **#73** (medium): **CVE-2025-69872** / GHSA-w8v5-vhqr-4h9v — unsafe pickle
deserialization in `diskcache`.

- Locked version: **5.6.3** (latest; vulnerable range `<= 5.6.3`)
- **No patched version** listed in the advisory (`first_patched_version: null`)

`diskcache` is in referia's optional **`llm` group**, added under **CIP-0006** for LLM response caching.

## Acceptance Criteria

- [x] Document how referia uses diskcache (cache keys, cache directory, trust boundary)
- [x] Confirm whether cache files can be influenced by untrusted users or shared environments
- [x] Choose mitigation: alternative cache backend, signed/trusted cache only, config to disable cache, or monitor for upstream fix
- [x] Dependabot alert #73 (now #176) dismissed or fixed with documented rationale
- [x] If code changes required, tests cover the chosen mitigation

## Implementation Notes

Pickle deserialization is unsafe when cache contents can be tampered with. For single-user review
notebooks the risk may be acceptable; for multi-user or web-deployed referia (CIP-000C web reviewer)
the risk profile differs — check both contexts.

Options to evaluate:

1. Disable disk cache by default in untrusted deployments
2. Switch to JSON/msgpack cache values where feasible
3. Replace `diskcache` with another backend when an patched release appears
4. Subscribe to GHSA-w8v5-vhqr-4h9v for upstream fix

## Related

- CIP: [CIP-0006](../../cip/cip0006.md) — introduced diskcache for LLM caching
- Dependabot alert #73: https://github.com/lawrennd/referia/security/dependabot/73
- No existing backlog item for this alert.

## Progress Updates

### 2026-08-13

Task created from Dependabot alert triage. No upstream patch available; assessment task rather than simple upgrade.

### 2026-12-28

The alert is now **#176**.

- **Use:** `LLMManager` caches replies (text and model version) and embedding
  vectors (lists of numbers). Keys are hashes of the request. The directory is
  `cache_dir`, by default `.llm_cache` in the working directory.
- **Trust boundary:** anyone who can write to that directory could run code as
  the user running referia. This is a low risk on a single-user machine and
  higher if the directory is shared or synced.
- **Upstream:** 5.6.4 is outside the advisory's range (`<= 5.6.3`) but does not
  fix the fault. Its only package code change is the version number. Upgrading
  would clear the alert, not the problem.
- **Mitigation:** the cache now uses `JSONOnlyDisk`, which stores JSON and
  refuses pickled entries. `diskcache.JSONDisk` alone is not enough, because it
  still unpickles rows marked as pickles. Refused or corrupt entries are cache
  misses. Entries written before this change are ignored.
- **Tests:** `tests/test_llm_cache_json_only.py`.

Merged in #198. Alert #176 dismissed as a tolerable risk with this rationale.
