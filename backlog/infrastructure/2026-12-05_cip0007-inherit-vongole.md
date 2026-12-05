---
id: "2026-12-05_cip0007-inherit-vongole"
title: "CIP-0007 Phase 4a: inherit vongole.Compute; drop relocated seeds"
status: "Completed"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
category: "infrastructure"
related_cips: []
owner: "lawrennd"
dependencies: []
tags:
- backlog
- infrastructure
- vongole
- cip0007
- phase4
---

# Task: inherit vongole.Compute

> Tracking entry for lynguine CIP-0007 Phase 4a (work lives in this repo).

## Description

Wire `referia.assess.compute.Compute` to inherit `vongole.Compute`, depend on
`vongole>=0.1.0a2`, and stop re-registering seeds already admitted upstream.

## Acceptance Criteria

- [x] `Compute` inherits `vongole.assess.compute.Compute`
- [x] Relocated seed names not duplicated in referia registry
- [x] Bound-method / `data=self` exceptions listed with Phase 5 removal date
- [x] referia test suite green (`tests/test_vongole_inheritance.py` + full suite)

## Related

- Lynguine CIP: 0007 Phase 4a
- Lynguine task: `2026-12-05_cip0007-referia-inherit-vongole`

## Progress Updates

### 2026-12-05

Completed on branch `cip0007-phase4-inherit-vongole`.
