---
id: "2026-12-23_cip002d-inherit-pipeline-discovery"
title: "Pipeline discovery: add inherit edges, topological order and cycle refusal"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002D"
---

# Task: Pipeline discovery: add `inherit` edges, topological order and cycle refusal

## Description

Extend `referia/assess/compute/pipeline.py::discover_pipeline_edges` so each
stage's `inherit` parent produces a directed edge alongside the declared store
producer→consumer edges. Return stages in deterministic topological order
(parents before children) and raise a clear error when the combined graph
contains a cycle.

## Acceptance Criteria

- [x] `inherit` links between referia stages produce edges (marked distinctly from store edges, e.g. `via: "inherit"` or `read_role: "inherit"`) without losing existing store producer→consumer edges.
- [x] Returned `stages` list is topologically ordered with deterministic tie-breaking so every ancestor precedes its descendants.
- [x] Cycles in store or `inherit` edges raise `ValueError` naming the cycle.
- [x] Unit tests cover linear and diamond `inherit` chains, mixed store + `inherit` graphs, cycle detection, and dialogue-study stage layouts.

## Implementation Notes

Work in a worktree; the live `/Users/neil/lawrennd/referia` checkout serves
`referia serve` on port 8002. Resolve relative `inherit.directory` /
`inherit.filename` paths against each stage's path under the study root.

## Related

- CIP: 002D

## Progress Updates

### 2026-12-23

Task created with Ready status after CIP-002D was accepted.

Completed: extended `discover_pipeline_edges` to emit `inherit` edges alongside declared store edges, verify acyclicity with cycle-path error messages, and return topologically ordered stages with deterministic tie-breaking.
