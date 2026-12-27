---
id: "001C"
title: "Several reviewers can use one web review at the same time without affecting each other's work"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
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
- [ ] When the server is reachable beyond one machine, each stored edit can be traced to a person

## Notes

Whether reviewers share one assessment or each score independently is not
settled here. See backlog task `2026-12-26_cip0039-review-model-decision`.

## References

- **Related Tenets**: user-oriented-convenience, explicit-implicit-separation, document-centric-management
- **Related Requirements**: REQ-0008, REQ-0009, REQ-000B

## Progress Updates

### 2026-12-26
Drafted from a review of the shared state behind `WebReviewer`.
