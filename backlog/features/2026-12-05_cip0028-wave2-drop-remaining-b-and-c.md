---
id: "2026-12-05_cip0028-wave2-drop-remaining-b-and-c"
title: "CIP-0028 Wave 2: Drop remaining B locals and C from YAML"
status: "Completed"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
category: "features"
related_cips: ["0028"]
owner: "lawrennd"
dependencies:
- "2026-12-05_cip0028-wave1-access-collapse-thin-b"
tags:
- backlog
- features
- cip0028
- phase5
- vongole
---

# Task: Wave 2 — remaining B hand-off + drop C from YAML

> Aligns with lynguine CIP-001E Wave 2. vongole Wave 2 B admissions already landed.

## Description

- Drop local registry / exception entries for remaining **B** names (vongole-admitted):
  - `run_format_share_compare`, `run_basis_share_compare`, `run_document_distance_analysis`
- Remove **C** names from `_compute_functions_list` / YAML surface (keep importable Python helpers):
  - `llm_classify_grounds`
  - `run_rebuild_speaker_turns`, `run_stories_follow_stories`, `run_analysis_multiverse`
  - `run_kind_reconstruction`, `run_basis_reconstruction`, `run_lens_reconstruction`
  - `subject_grain_propose_split`, `subject_grain_name_focus_topic`, `subject_grain_ensure_seed_names`
- Update any `_interface.yaml` / study configs that called **C** names

## Acceptance Criteria

- [x] Remaining **B** names no longer dual-registered locally
- [x] **C** names absent from YAML compute registry list
- [x] Exception frozenset contains only names not yet cleared (ideally empty before Wave 3)
- [x] Config/fixture migrations for removed YAML names documented or applied
- [x] Tests green

## Implementation Notes

- Inventory lock: lynguine CIP-001E (2026-12-05)
- Do not reintroduce `function: self._…` or `data=self`

## Related

- CIP: 0028
- Cross-repo: lynguine CIP-001E Wave 2; vongole CIP-0002 Wave 2 (Completed)

## Progress Updates

### 2026-12-05

Task created on CIP-0028 Accept.

### 2026-12-05 (Wave 2 implementation)

- Added Wave 2 B names to `_VONGOLE_RELOCATED_SEEDS`; emptied `_BOUND_METHOD_REGISTRY_EXCEPTIONS`
- Removed B locals + C YAML registry entries; Python `self._*` helpers retained
- Migrated `examples/subject_grain_uq` Propose/Name/ensure to Python-only notes
- Updated inheritance / registry tests for Wave 2
- Wave 2 suite green (504 passed: inheritance, wrappers, distance, compare, stores, grounds, multiverse, sequence, verify, mppca, web)
