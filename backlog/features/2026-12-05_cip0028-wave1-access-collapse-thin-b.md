---
id: "2026-12-05_cip0028-wave1-access-collapse-thin-b"
title: "CIP-0028 Wave 1: Retire liquid; drop thin B local registry entries"
status: "Ready"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
category: "features"
related_cips: ["0028"]
owner: "lawrennd"
dependencies: []
tags:
- backlog
- features
- cip0028
- phase5
- vongole
---

# Task: Wave 1 — access collapse + thin B local drop

> Aligns with lynguine CIP-001E Wave 1. vongole Wave 1 B admissions already landed.

## Description

- Retire referia YAML name `liquid`; configs use lynguine `render_liquid`
- Remove local registry / `_BOUND_METHOD_REGISTRY_EXCEPTIONS` entries for vongole-admitted thin **B** names:
  - `pipeline_dag_figure`, `pipeline_stage_params_md`, `named_store_status`
  - `run_wordlist_floor`, `run_question_type_stress`
- Shrink the exception frozenset after each removal; keep unrestricted profile only until Wave 3

## Acceptance Criteria

- [ ] No referia registry entry for `liquid` with `data=self`
- [ ] Thin **B** names resolve via vongole under inheritance, not local bound wrappers
- [ ] `_BOUND_METHOD_REGISTRY_EXCEPTIONS` no longer lists Wave 1 names
- [ ] Inheritance / compute tests updated and green

## Implementation Notes

- Grep study configs for `function: liquid` and migrate
- Prefer hard cut over deprecation alias if call sites are few

## Related

- CIP: 0028
- Cross-repo: lynguine CIP-001E Wave 1; vongole CIP-0002 Wave 1 (Completed)

## Progress Updates

### 2026-12-05

Task created on CIP-0028 Accept; inventory locked in CIP-001E.
