---
id: "2026-12-05_cip0028-wave3-sole-restricted"
title: "CIP-0028 Wave 3: Sole restricted profile + empty exception frozenset"
status: "Completed"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
category: "features"
related_cips: ["0028"]
owner: "lawrennd"
dependencies:
- "2026-12-05_cip0028-wave2-drop-remaining-b-and-c"
tags:
- backlog
- features
- cip0028
- phase5
- restricted-mode
---

# Task: Wave 3 — sole restricted + empty exceptions

> Aligns with lynguine CIP-001E Wave 3 / end state (2).

## Description

- Default `compute_profile="restricted"` on `referia.Compute`
- `_BOUND_METHOD_REGISTRY_EXCEPTIONS == frozenset()`
- `_compute_functions_list` has no bound methods and no `data=self` assessment rows
- CI tripwires: fail closed on unknown YAML names; assert empty exceptions + restricted default

## Acceptance Criteria

- [x] Default profile is `restricted`
- [x] Exception frozenset empty
- [x] `tests/test_vongole_inheritance.py` (or successor) asserts end state (2)
- [x] Unknown YAML compute names raise clearly
- [x] REQ-001B acceptance criteria met; CIP-0028 ready for Implemented

## Implementation Notes

- Prefer changelog note over dual-path shims
- Shims that reintroduce `data=self` are forbidden
- Parallel local / LLM YAML list removed; helpers remain as Python APIs

## Related

- CIP: 0028
- Requirement: REQ-001B
- Cross-repo: lynguine CIP-001E Wave 3

## Progress Updates

### 2026-12-05

Task created on CIP-0028 Accept.

### 2026-12-05 (later)

Implemented: default restricted; `_compute_functions_list` returns parent only;
Wave 3 tripwires; example configs noted Python-only for former local YAML names.

### 2026-12-05 (merged)

PR #101 merged; CIP-0028 Closed.
