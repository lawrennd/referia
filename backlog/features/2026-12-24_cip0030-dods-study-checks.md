---
id: "2026-12-24_cip0030-dods-study-checks"
title: "Add checks to the dods-pub-dialogue study"
category: "features"
status: "Proposed"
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

- [ ] `expect` values come from `2026-12-17_dialogue-analyser-write-up.docx`, with the section cited in `source`.
- [ ] Stages before the paid LLM stages use `on_fail: stop`.
- [ ] `referia check` reports no errors for the study.
- [ ] `_snapshots/` is ignored by git in the study.

## Implementation Notes

The study now has 71 reports and the write-up covered 66, so the first runs
will need `--accept` with a reason, or new reference counts.

## Related

- CIP: 0030 (Implementation Plan, step 4)

## Progress Updates

### 2026-12-24

Task created with Proposed status when CIP-0030 was accepted.
