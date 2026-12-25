---
id: "2026-12-25_cip002f-freshness-misses-inherited-stores"
title: "Variants stay current when a store they read through inherit changes"
status: "Completed"
priority: "High"
created: "2026-12-25"
last_updated: "2026-12-25"
category: "bugs"
related_cips: ["002F", "0032"]
owner: "Neil Lawrence"
dependencies: ["2026-12-25_cip002f-owned-parameters-linked"]
tags:
- backlog
- variants
- freshness
---

# Task: Record the stores a variant stage reads through `inherit`

## Description

`_shared_inputs` lists the stores in a stage's own frontmatter. A stage that
gets its input through `inherit` declares none, so only its config and
`parameters.yml` are hashed. On dods-pub-dialogue every stage after `00_fetch`
inherits, and `03_cluster` records:

```yaml
inputs:
  03_cluster.md: ...
  _data/03_cluster/parameters.yml: ...
```

`phrases.parquet`, the input to the clustering, is missing. Removing half of the
primary's phrases leaves every variant `current`. A gather that relies on
`variant_statuses` (CIP-0032) then combines branches built from different
extractions.

## Acceptance Criteria

- [x] A stage records every shared store and parameters file it reads, including those reached through one or more `inherit` links.
- [x] Changing an inherited shared store marks the variant `out_of_date`, naming the file and the earliest affected stage.
- [x] Stores and parameters owned by the variant are not listed as shared inputs.
- [x] Records written before this change are not called stale just because they lack the new entries. An unrecorded input counts as changed only if the primary file was modified after the recorded run started.
- [x] A config that cannot be read raises an error naming the stage.

## Implementation Notes

`Interface.from_file` already resolves `inherit` without opening a stage table.
Read the stores from the resolved interface so that `along` and `ignore` have the
same effect as they do when the stage is opened.

The rule for old records matters because a false "out of date" on a prompt
variant asks for a new paid extraction.

Directory readers (`source` and `glob`) are not covered. The only stage that uses
one on a variant study is the gather, which is primary-only.

## Related

- CIP: 002F ("Keeping variants current"), 0032
- Task: 2026-12-24_cip002f-out-of-date

## Progress Updates

### 2026-12-25

Task created.

Fixed. `_shared_inputs` takes the stores from the resolved interface
(`_resolved_reads`). `_changed_inputs` holds the comparison for both recording
and reporting, with the rule for older records: the run start comes from the
run's `run.yml`, and an input counts as changed when that file is missing.
Tests are in `tests/test_cip002f_inherited_inputs.py`.
