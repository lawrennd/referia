---
id: "2026-12-25_serve-root-scans-snapshots"
title: "referia serve --root reports duplicate permalinks once a run has taken a snapshot"
status: "Completed"
priority: "Medium"
created: "2026-12-25"
last_updated: "2026-12-25"
category: "bugs"
related_cips: ["0030", "002F"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- serve
- snapshots
---

# Task: Page discovery must skip `_snapshots/` and `_runs/`

## Description

`referia run --refresh` writes a snapshot to `_snapshots/<name>/`, which holds
real copies of each stage page. Page discovery skipped `_variants/` (CIP-002F)
but not `_snapshots/` or `_runs/`, so `referia serve --root .` stopped with
`Duplicate permalink '/01_chunk/'`. Path-mode config discovery (`iter_configs`)
had the same gap.

## Acceptance Criteria

- [x] The permalink scan skips `_snapshots/` and `_runs/`.
- [x] `iter_configs` skips them as well.
- [x] Tests cover both scans, and check the skip names against the folder constants.

## Related

- CIP: 0030 (snapshots), 002F (variant folders skipped in the same way)

## Progress Updates

### 2026-12-25
Found when serving the dods-pub-dialogue study during a primary run. Fixed on
branch `cip0030-skip-snapshots-in-page-scan`.
