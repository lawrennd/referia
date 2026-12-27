---
id: "2026-12-27_effect-registry-never-read"
title: "Run planning never reads the compute registry, so declared external effects are missed"
status: "Completed"
priority: "High"
created: "2026-12-27"
last_updated: "2026-12-27"
category: "bugs"
related_cips: ["002D", "0034", "002A"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- run
- compute
- diagnostics
---

# Task: Read the compute registry when planning a run

## Description

`populate_compute_effects` (`referia/assess/runner.py`) called
`_compute_functions_list(data)`, but the method takes no argument. Every call
raised `TypeError`, which was caught and logged at debug level. The declared
`effect` was therefore never used, and only the `llm_` name prefix marked a
function as external.

Every external function in the current built-in registry starts with `llm_`, so
those were still caught. A study's own candidate function declared with
`effect="external"` under another name was not: the plan did not count its rows
and `referia run` did not ask for confirmation.

The unit test missed this because its fake registry accepted the extra argument.

## Acceptance Criteria

- [x] The registry is read with the real method signature.
- [x] The fake registry in the tests has the same signature as the real one.
- [x] A candidate declared `effect="external"` is counted and needs confirmation.

## Related

- CIP: 002D (run CLI), 002A (candidate functions), 0034
- Found while adding the registry warning in `2026-12-25_run-row-errors-masked`

## Progress Updates

### 2026-12-27

Found and fixed together with the `--dry-run` registry warning, which uses the
same lookup. Runs that call such a candidate now ask for confirmation, or need
`--yes`.
