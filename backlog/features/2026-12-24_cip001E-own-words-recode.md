---
id: "2026-12-24_cip001E-own-words-recode"
title: "CIP-001E: own-words recode pass and the columns that wait on it"
category: "features"
status: "Proposed"
priority: "Low"
created: "2026-12-24"
last_updated: "2026-12-24"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "001E"
---

# Task: CIP-001E own-words recode pass

## Description

CIP-001E's last open item is the own-words recode. Everything else in that CIP has landed. Several outputs are explicitly waiting for this coding pass:

- `09_validate` is the word-list floor only; own-words validation is deferred.
- Stories-follow-stories (`run_stories_follow_stories`) has an own-words column still to come.
- The analysis-choice product (`run_analysis_multiverse`) has own-words coding variants still to come.

This task records that wait, so the CIP has a tracked follow-up. It is a real coding pass, not a listing stub.

## Acceptance Criteria

- [ ] Decide the own-words coding scheme and where it runs (which stage page, which store)
- [ ] Own-words codes are produced and saved alongside the main-run 07 codes
- [ ] `09_validate` gains an own-words check beyond the word-list floor
- [ ] Stories-follow-stories and the analysis-choice product read the own-words codes
- [ ] CIP-001E's last Implementation Status item is ticked

## Implementation Notes

Scope and scheme are not yet decided, hence Proposed rather than Ready.

## Related

- CIP: 001E

## Progress Updates

### 2026-12-24

Task created during the housekeeping pass, so CIP-001E (In Progress) has a backlog task for its remaining item.
