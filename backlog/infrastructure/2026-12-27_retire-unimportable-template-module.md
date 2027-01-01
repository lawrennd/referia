---
id: "2026-12-27_retire-unimportable-template-module"
title: "Remove or repair referia/template.py and Sys.extract_file"
status: "Completed"
priority: "Low"
created: "2026-12-27"
last_updated: "2027-01-01"
category: "infrastructure"
related_cips: ["0041"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- cleanup
---

# Task: Remove or repair two pieces of unused code

> **Note**: Backlog tasks are DOING the work defined in CIPs (HOW).

## Description

Two pieces of code in the package have no working callers:

- `referia/template.py` cannot be imported. It needs `referia.log`, which does not
  exist. Its first comment says it was meant to take over work done in `assess`.
- `Sys.extract_file` is not called in the repository. Its docstring promises a
  string, but it returns a `CompletedProcess`. It also uses `filename` when the view
  has no `source`.

## Acceptance Criteria

- [x] Each is either removed, or repaired and tested

## Implementation Notes

Check notebooks and other repositories for uses first. Removing `template.py` also
removes 22 of the ty findings counted in CIP-0041.

## Related

- CIP: 0041

## Progress Updates

### 2026-12-27

Task created.

### 2027-01-01

`template.py` is removed. Nothing in this repository, its notebooks or the related
repositories imports it. `Sys.extract_file` is still to do.

`Sys.extract_file` is removed, with the test that only covered it. Nothing in this repository or
the related ones calls it.
