---
id: "2026-12-05_lynguine-cip0011-phase-api-hooks"
title: "Lynguine CIP-0011: Point referia hooks and examples at real phase API"
status: "Completed"
priority: "High"
created: "2026-12-05"
last_updated: "2026-12-05"
category: "features"
related_cips: []
owner: "lawrennd"
dependencies: []
tags:
- backlog
- features
- lynguine-cip0011
- compute
- phases
- cross-repo
---

# Task: Referia phase-API hooks and examples

> Cross-repo DO for **lynguine CIP-0011** (compute phase wiring). Not referia CIP-0011 (interactive viewers).

## Description

After lynguine ships the phase pipeline:

1. Replace referia v2 shims that call  
   `compute.run(data=self, interface={"compute": self._precompute|_postcompute})`  
   with the real phase API (`run_pipeline` / `compute_pre` / `compute_post` / documented wrappers).
2. Keep **two concepts** distinct in docs: score-item `type: precompute`/`postcompute` (review UI hooks) vs interface `precompute:`/`postcompute:` (engine phases).
3. Fix examples that advertise top-level `postcompute` + `column_args` as if already end-to-end (e.g. `examples/llm_integration_example.yml`) so they match the wired engine.
4. Update quickstart / assess docs that call `run_all` without explaining `pre`/`post` semantics.

## Acceptance Criteria

- [x] No remaining hook path that only works by renaming lists into `interface["compute"]`
- [x] Review score hooks still run (pre and post)
- [x] Example YAML that uses interface phases runs under default restricted + honest dispatch
- [x] Docs distinguish UI hook types from interface phase keys

## Implementation Notes

- Hooks call `Compute.run` with explicit `precompute` / `postcompute` keys (lynguine CIP-0011)
- Docs/quickstart: `run_all(data)` for pipeline; `run_all(data, interface)` is compute-only

## Related

- Upstream CIP: [lynguine CIP-0011](https://github.com/lawrennd/lynguine/blob/main/cip/cip0011.md)
- Lynguine tasks: `2026-12-05_cip0011-contract-tests`, `2026-12-05_cip0011-engine-phase-orchestration`
- Touches: `referia/assess/data.py`, review hooks, `examples/llm_integration_example.yml`

## Progress Updates

### 2026-12-05

Task created as referia-side follow-through for lynguine CIP-0011 backlog breakdown.

### 2026-12-05 (later)

Completed on branch `cip0011-phase-api-hooks`: data hooks, tests, example YAML, compute/quickstart/basic_concepts docs.
