---
id: "001C"
title: "Several reviewers can use one web review at the same time without affecting each other's work"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-27"
related_tenets:
  - "user-oriented-convenience"
  - "explicit-implicit-separation"
  - "document-centric-management"
stakeholders:
  - "reviewers"
  - "review authors hosting a shared review"
tags:
  - web
  - concurrency
  - multi-user
---

# REQ-001C: Several reviewers can use one web review at the same time

> **Remember**: Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

Two people, or one person with two browser tabs, can work on the same review
at once. Each edit reaches the record that was on screen when it was made.
One person's navigation, filters, Save or Reload does not change what another
person sees or lose their work. Where two people change the same cell, they
are told.

**Why this matters**: An assessment recorded against the wrong person is worse
than a failed save, because nothing shows that it happened.

**Who benefits**: Reviewers sharing a study; anyone who opens two tabs; authors
who need to trust the stored assessments.

## Acceptance Criteria

- [ ] An edit is written to the record shown on the page it was made on, whatever other pages are open
- [ ] Moving, filtering or sorting in one session leaves other sessions' pages unchanged
- [ ] Save and Reload act only on the edits of the session that asked for them
- [ ] A reviewer whose edit would overwrite a newer value is shown that value before anything is lost
- [ ] A long-running compute in one session does not stop other sessions from responding
- [ ] For any stored value, a reviewer can see who last edited it and whether that was a person or a machine, or that this is not known
- [ ] For a value last edited by a machine, a reviewer can see who launched it
- [ ] A review can be set up so that reviewers share one assessment, or so that each scores independently

## Notes

Both review models are needed (decided 2026-12-27). CIP-0039 covers the shared
model and CIP-0043 the independent one.

The last editor is not known for values stored before CIP-0038, values edited outside
referia, and, for now, values in series stores.

## References

- **Related Tenets**: user-oriented-convenience, explicit-implicit-separation, document-centric-management
- **Related Requirements**: REQ-0008, REQ-0009, REQ-000B

## Progress Updates

### 2026-12-26
Drafted from a review of the shared state behind `WebReviewer`.

### 2026-12-27
Added both review models, and last-editor criteria that cover machine edits and apply
to local use as well as shared servers.
