---
id: "2026-12-26_cip0038-bind-guard-and-csrf"
title: "Refuse open network binds and cross-site posts"
category: "features"
status: "In Progress"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0038"
---

# Task: Refuse open network binds and cross-site posts

## Description

Stop `referia serve` binding to a non-loopback address without authentication,
and require a matching `Origin` and a token on state-changing requests.

## Acceptance Criteria

Bind guard (step 1):

- [ ] A non-loopback `--host` without authentication exits with an explanation
- [ ] The check covers values that bind every interface without looking like it: an
      empty string and `0`, as well as `0.0.0.0` and `::`
- [ ] A host name is accepted only if every address it resolves to is loopback
- [ ] The check runs before any config is loaded
- [ ] An explicit override starts the server and logs a warning
- [ ] Loopback use needs no new options

Cross-site posts (step 2):

- [ ] A post with a wrong `Origin` or no token changes nothing

## Implementation Notes

The bind guard can ship first. The token needs a session, so it follows
`2026-12-26_cip0039-session-store`. The `htmx:configRequest` listener can add it.

## Related

- CIP: 0038 (steps 1 and 2)
- Requirement: REQ-000B

## Progress Updates

### 2026-12-26

Task created with Proposed status.

### 2026-12-27

Started step 1. The criteria are grouped by step, and the host values that need
covering are listed. Step 2 still waits for `2026-12-26_cip0039-session-store`, so
this task stays open after step 1.
