---
id: "2026-12-05_cip0028-wave1-access-collapse-thin-b"
title: "CIP-0028 Wave 1: Retire liquid; drop thin B local registry entries"
status: "Completed"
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

> Aligns with lynguine CIP-001E Wave 1. vongole Wave 1 B admissions on `cip0002-phase5-admission` (`6b50515`).

## Description

- Retire referia YAML name `liquid`; configs use lynguine `render_liquid`
- Remove local registry / `_BOUND_METHOD_REGISTRY_EXCEPTIONS` entries for vongole-admitted thin **B** names:
  - `pipeline_dag_figure`, `pipeline_stage_params_md`, `named_store_status`
  - `run_wordlist_floor`, `run_question_type_stress`
- Shrink the exception frozenset after each removal; keep unrestricted profile only until Wave 3

## Acceptance Criteria

- [x] No referia registry entry for `liquid` with `data=self`
- [x] Thin **B** names resolve via vongole under inheritance, not local bound wrappers
- [x] `_BOUND_METHOD_REGISTRY_EXCEPTIONS` no longer lists Wave 1 names
- [x] Inheritance / compute tests updated and green

## Implementation Notes

- No study configs used `function: liquid` (viewer `liquid:` keys unchanged)
- Local Python helpers (`_pipeline_dag_figure`, etc.) remain for notebooks; YAML admission removed
- **Pin**: referia `uv.sources` still tracks vongole `main` until `cip0002-phase5-admission` is pushed/merged; local verify used editable path install of that worktree

## Related

- CIP: 0028
- Cross-repo: lynguine CIP-001E Wave 1; vongole CIP-0002 Wave 1 (`6b50515`)

## Progress Updates

### 2026-12-05

Task created on CIP-0028 Accept; inventory locked in CIP-001E.

### 2026-12-05 (later)

Wave 1 code landed: liquid retired; thin B moved to `_VONGOLE_RELOCATED_SEEDS`; tests green against path-installed vongole `6b50515`.
