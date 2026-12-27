---
id: "2026-12-26_cip0038-bind-guard-and-csrf"
title: "Refuse open network binds and cross-site posts"
category: "features"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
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

- [ ] A non-loopback `--host` without authentication exits with an explanation
- [ ] An explicit override starts the server and logs a warning
- [ ] A post with a wrong `Origin` or no token changes nothing
- [ ] Loopback use needs no new options

## Implementation Notes

The bind guard can ship first. The token needs a session, so it follows
`2026-12-26_cip0039-session-store`. The `htmx:configRequest` listener can add it.

## Related

- CIP: 0038 (steps 1 and 2)
- Requirement: REQ-000B

## Progress Updates

### 2026-12-26

Task created with Proposed status.
