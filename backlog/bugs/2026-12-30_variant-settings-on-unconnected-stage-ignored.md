---
id: "2026-12-30_variant-settings-on-unconnected-stage-ignored"
title: "A variant's settings are ignored on a stage that does not follow its first changed stage"
status: "Completed"
priority: "High"
created: "2026-12-30"
last_updated: "2026-12-30"
category: "bugs"
related_cips: ["002F", "0023", "0045"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- variants
- multiverse
---

# Task: Apply a variant's settings to every stage it changes

## Description

A variant can change settings on several stages. If one of those stages does not depend on
the first one changed, its settings are dropped without a warning. The variant uses the
primary run's results for that stage and is reported as `current`.

`owned_stages` in `referia/assess/variants.py` takes the first changed stage and the stages
that follow from it. A changed stage on another path through the pipeline is left out, so it
gets links to the primary run's results and parameters.

**Reproduced on `main` on 2026-12-30** with a synthetic study in which `02_more` and `03_next`
both read the output of `01_copy`, and neither reads the other:

```yaml
- name: q
  set:
    02_more: {suffix: z}
    03_next: {tail: u}
```

| | Seen | Should be |
|---|---|---|
| Checking and building the variant | no error or warning | no error or warning |
| Stages it owns | `02_more` | `02_more`, `03_next` |
| Stages a default run covers | `02_more` | `02_more`, `03_next` |
| `03_next` results | the primary run's, made with `tail: t` | its own, made with `tail: u` |
| Status after the run | `current` | `current`, once both have run |

`plan_run` with `only="03_next"` is refused, because the stage is said to belong to the primary
run. So the analyst cannot work around this by running the stage directly.

A comparison between branches would show no effect for the ignored choice, which is easily
read as a finding. CIP-0023 Phase 3 would let analysts combine choices freely, which makes
this case more likely.

None of the variants declared in `dods-pub-dialogue` is affected.

## Acceptance Criteria

- [x] A variant owns every stage whose settings it changes, and every stage that follows from one of them. Primary-only stages are still never owned
- [x] A default run of the variant leaves no owned stage out of date, on whichever path it lies
- [x] `--from`, `--to` and `--only` accept any owned stage and still refuse the others
- [x] A folder built before this fix, for a variant that is affected, is not reported as `current`
- [x] Rebuilding such a folder replaces its links with stores of its own, and does not change the primary run's files
- [x] Declared reuse (`reuse`, CIP-0045) works for a variant that changes two unconnected stages
- [x] Variants whose changed stages all follow from the first own and run the same stages as before
- [x] The case above is a test, and it fails without the fix

## Implementation Notes

- `owned_stages` should start from every stage with a changed value, not only the one that
  `first_changed_stage` returns.
- Ownership alone is not enough. `plan_run` starts a variant from a single stage
  (`first_changed_stage` or `rerun_from`), and `select_run_stages` then adds only what follows
  from it. A second path would be owned but never run.
- The saved manifest lists `owned_stages`, and `variant_freshness` relies on it. Folders
  already built keep the old list until they are rebuilt. Comparing the list with the one the
  current code gives would find them.
- `first_changed_stage` is shown in `referia variants list` and on the web page. It can stay as
  the earliest changed stage.
- Until this is fixed, `check_variants` could refuse such a variant. That is a smaller change
  and prevents wrong results, but does not allow the combination.

## Related

- CIP: 002F (which stages a variant owns)
- CIP: 0023, Phase 3 (choosing which combinations to run)
- CIP: 0045, step 1 (`reuse`, in the pull request that tracks reused results). That change
  edits the same functions, so merge it before starting this task

## Progress Updates

### 2026-12-30

Found while adding tests for CIP-0045 step 1.

Accepted and fixed on the same day. Tests are in `tests/test_variant_unconnected_stages.py`.

- A default run covers every out-of-date stage and those that follow from it, or every owned
  stage if none is out of date. The second criterion first said that a run covers all owned
  stages even when only one path is out of date. That would rerun stages that are current,
  and with `--refresh` could repeat paid calls, so the wording was changed.
- A folder built before the fix is `out of date`, with the note "its settings were not
  applied". The next run through `referia run --variant` rebuilds it.
- The same check covers a value that matched the primary run's when the folder was built, and
  no longer does.
- The pipeline graph still misses stores listed under `specifications` or `source`
  (CIP-0023, Phase 3). A stage that reads only through those is not seen as following from
  the stages that write them, so a variant does not own it.
