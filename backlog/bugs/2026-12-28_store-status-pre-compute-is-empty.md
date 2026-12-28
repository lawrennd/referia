---
id: "2026-12-28_store-status-pre-compute-is-empty"
title: "A named_store_status pre-compute gives an empty result"
status: "Proposed"
priority: "Medium"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "bugs"
related_cips: ["0017", "0028", "0044"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- bug
- compute
---

# Task: A named_store_status pre-compute gives an empty result

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

A configuration that fills `store_status` with a pre-compute gets `{}`, so its views show
no file names, sizes or dates. All 30 surveyed configurations that show store status do it
this way.

The registered `named_store_status` needs the interface and the data, and a compute entry
gives it neither. `Compute._named_store_status` supplies both, but CIP-0028 Wave 1
(`dc980e4`, 2026-12-05) took it out of the registry, so configurations no longer reach it. The tests call
the method itself, so they did not show this.

`store_status: true` (CIP-0044, step 3) calls the method and gives the full status.

## Acceptance Criteria

- [ ] It is decided whether to mend the pre-compute, or to move configurations to
      `store_status: true` and have the pre-compute say why it is empty
- [ ] A test uses a configuration with the pre-compute, not the method

## Related

- `2026-12-28_cip0044-store-status`
