---
id: "2026-12-24_cip0030-dods-study-checks"
title: "Add checks to the dods-pub-dialogue study"
category: "features"
status: "Completed"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0030-stage-checks"
related_cips:
  - "0030"
---

# Task: Add checks to the `dods-pub-dialogue` study

## Description

Once `checks` works, add checks to `dods-pub-dialogue` for phrase counts,
cluster counts and failed rows, and add `_snapshots/` to its `.gitignore`.

The work is done in the study's repository; this task tracks it from referia.

## Acceptance Criteria

- [x] `expect` values come from `2026-12-17_dialogue-analyser-write-up.docx`, with the section cited in `source`.
- [x] Stages before the paid LLM stages use `on_fail: stop`.
- [x] `referia check` reports no errors for the study.
- [x] `_snapshots/` is ignored by git in the study.

## Implementation Notes

The study now has 71 reports and the write-up covered 66, so the first runs
will need `--accept` with a reason, or new reference counts.

## Related

- CIP: 0030 (Implementation Plan, step 4)

## Progress Updates

### 2026-12-24

Task created with Proposed status when CIP-0030 was accepted.

Completed. Checks are in the study's stage files (01_chunk, 02_extract,
02_embed, 03_cluster), all with `on_fail: stop` and sources citing the
write-up (mlatcl/dods-pub-dialogue PR #7). Cluster counts use the `items`
measure (referia PR #154). `_snapshots/` is in the study's `.gitignore`.
The study has 71 reports against the write-up's 66, and its codebook is
stale (36,765 phrases clustered against 39,745), so five checks fail until
the next run, which needs `--accept` with a reason.
