---
id: "001B"
title: "YAML-callable compute resolves only lynguine access ∪ vongole-admitted names; restricted is the sole profile"
status: "Validated"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
related_tenets:
  - "progressive-augmentation"
  - "explicit-implicit-separation"
  - "user-oriented-convenience"
stakeholders:
  - "review authors configuring _referia.yml compute"
  - "maintainers of the lynguine → vongole → referia stack"
tags:
  - compute
  - vongole
  - restricted-mode
  - yaml
---

# REQ-001B: YAML-callable compute is vongole ∪ lynguine access only; restricted is sole

> Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

Review YAML may call only assessment compute names that are **admitted through vongole** or **lynguine access compute**. There is no parallel referia YAML admission path for bound methods, `data=self` wrappers, or ad-hoc local registry exceptions. The default (and sole) compute profile is **restricted**: unknown names fail closed.

Study-specific or interactive helpers may still exist as **Python APIs** for notebooks and drivers; they simply are not YAML-callable assessment names.

**Why this matters**: Progressive augmentation keeps review convenience in referia while verified assessment seeds live in vongole. Explicit/implicit separation means referia must not smuggle a second admission path past the inheritance stack. Users get a predictable surface: what YAML can call is what the verified registry admits.

**Who benefits**: Config authors (clear failure modes); stack maintainers (one admission path); anyone relying on restricted-mode guarantees.

## Acceptance Criteria

- [x] YAML-callable assessment names resolve only via vongole admission ∪ lynguine access compute
- [x] Bound-method / `data=self` exception set for YAML admission is empty
- [x] Default `compute_profile` is `restricted` (no unrestricted default)
- [x] Unknown YAML compute names fail closed with a clear error
- [x] Study/orchestrator helpers that are not admitted remain usable from Python but not from YAML compute

## Notes (Optional)

Implements the referia-side outcome of lynguine CIP-001E end state (2). HOW: [CIP-0028](../cip/cip0028.md); vongole admissions: [vongole CIP-0002](https://github.com/lawrennd/vongole/blob/main/cip/cip0002.md).

## References

- **Related Tenets**: progressive-augmentation, explicit-implicit-separation, user-oriented-convenience
- **Program CIP**: [lynguine CIP-001E](https://github.com/lawrennd/lynguine/blob/main/cip/cip001E.md)

## Progress Updates

### 2026-12-05

Requirement filed on CIP-0028 Accept; status In Progress with Wave backlog.

### 2026-12-05 (Wave 3)

CIP-0028 Wave 3 implemented: sole restricted default; no parallel referia YAML
admission; tripwire tests green.

### 2026-12-05 (Validated)

PR #101 merged to `main`; CIP-0028 Closed. Acceptance criteria verified.
