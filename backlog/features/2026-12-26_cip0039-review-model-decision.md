---
id: "2026-12-26_cip0039-review-model-decision"
title: "Decide whether reviewers share an assessment or score independently"
category: "features"
status: "Completed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0039"
  - "0043"
---

# Task: Decide whether reviewers share an assessment or score independently

## Description

CIP-0039 assumes reviewers share one assessment. Some reviews, such as marking by
two examiners, need independent scores. The choice changes the output data, so it
must come before the session work.

## Acceptance Criteria

- [x] The decision is recorded in CIP-0039
- [x] If independent scoring is needed, a CIP covers the reviewer key, visibility and reconciliation

## Implementation Notes

Questions to answer:

- Which current studies have more than one reviewer per record?
- May a reviewer see another's scores before submitting their own?
- Who reconciles differences, and is the original kept?
- Should one server support both models, chosen per config?

## Related

- CIP: 0039
- Requirement: REQ-001C

## Progress Updates

### 2026-12-26

Task created with Proposed status.

### 2026-12-27

Decided: both models are needed, chosen for each field. CIP-0043 covers independent
scoring. When reviewers see each other's scores is a config setting, and reconciling them
is left to a later pipeline stage. The studies behind the decision were not listed.
