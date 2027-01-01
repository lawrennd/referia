---
id: "2027-01-01_dependabot-bleach-pillow"
title: "Clear the bleach and Pillow alerts"
status: "In Progress"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "infrastructure"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- security
- dependabot
- bleach
- pillow
---

# Task: Clear the bleach and Pillow alerts

## Description

| Alert | Package | Severity | Advisory | Fix |
|---|---|---|---|---|
| #187 | Pillow 13.0.0 | medium | CVE-2026-137940 | merged upstream for 13.1.0, due 2027-01-02 |
| #188 | bleach 6.4.0 | medium | GHSA-g75f-g53v-794x | none: bleach is no longer maintained |

bleach comes only from nbconvert, which stopped using it in 7.18.0.

The Pillow fault is a crash in `ImageMath` division and modulo by -1. referia
does not use `ImageMath`.

## Acceptance Criteria

- [x] nbconvert is at 7.18.0 or later and `uv.lock` has no bleach
- [ ] Pillow is at 13.1.0 or later
- [ ] Alerts #187 and #188 closed

## Implementation Notes

When Pillow 13.1.0 is out, run `uv lock --upgrade-package pillow`.

## Progress Updates

### 2027-01-01

Task created and nbconvert updated.
