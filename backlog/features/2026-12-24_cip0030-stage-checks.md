---
id: "2026-12-24_cip0030-stage-checks"
title: "checks between stages, with --accept"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0030-run-summary"
related_cips:
  - "0030"
---

# Task: `checks` between stages, with `--accept`

## Description

Add a top-level `checks` key (CIP-0030 Part 3). Each check names a store, an
optional `where`, a `measure` (`rows`, `missing`, `distinct`, `min`, `max` or
`value`), a limit (`expect` with `tolerance`, `min`, `max`, or `max_change`)
and `on_fail` (`warn` by default, or `stop`).

Checks run after a stage saves and before the next opens. Results go into the
run record and appear on the stage's page. `referia run --accept "NAME: reason"`
stores a reason for a failed check. A run is accepted when every check passes
or has a reason, and it then becomes the comparison for `max_change`.

## Acceptance Criteria

- [ ] `referia check` reports unknown stores, columns and measures, and refuses two checks with the same name in one stage.
- [ ] `checks` is never inherited.
- [ ] A failed `stop` check keeps the stage's output and does not open the next stage.
- [ ] A failed `warn` check lets the run continue and is shown on the page.
- [ ] An accepted run becomes the `max_change` comparison; an unaccepted run does not.
- [ ] Referia never changes `expect`.

## Implementation Notes

`max_change` needs a previous accepted run, which comes from `run.yml`. It
does not need the row records. With variants (CIP-002F), compare only with the
variant's own runs.

## Related

- CIP: 0030 (Part 3)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0030 was accepted.

Implemented: `referia/assess/stage_checks.py` parses and evaluates checks;
`referia run --accept "NAME: REASON"` records reasons, and `run.yml` gains
`accepted` and per-stage `checks`. `referia check` validates measures, names,
stores and columns. The stage page and the RunButton status show results.
Run ids now carry a random suffix, so runs started in the same second no
longer overwrite each other's records.
