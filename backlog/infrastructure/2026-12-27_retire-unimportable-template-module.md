---
id: "2026-12-27_retire-unimportable-template-module"
title: "Remove or repair referia/template.py and System.extract_file"
status: "Proposed"
priority: "Low"
created: "2026-12-27"
last_updated: "2026-12-27"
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
- `System.extract_file` is not called in the repository. Its docstring promises a
  string, but it returns a `CompletedProcess`. It also uses `filename` when the view
  has no `source`.

## Acceptance Criteria

- [ ] Each is either removed, or repaired and tested

## Implementation Notes

Check notebooks and other repositories for uses first. Removing `template.py` also
removes 24 of the mypy errors counted in CIP-0041.

## Related

- CIP: 0041

## Progress Updates

### 2026-12-27

Task created.
