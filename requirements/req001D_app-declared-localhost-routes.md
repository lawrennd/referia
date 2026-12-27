---
id: "001D"
title: "A served referia app can expose extra local HTTP endpoints"
status: "Proposed"
priority: "High"
created: "2026-12-26"
last_updated: "2026-12-26"
related_tenets:
  - "user-oriented-convenience"
  - "explicit-implicit-separation"
stakeholders:
  - "App authors who need a localhost callback beside review pages"
  - "Operators serving referia on 127.0.0.1"
tags:
  - requirement
  - web
  - serve
  - security
---

# REQ-001D: A served referia app can expose extra local HTTP endpoints

> Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

A referia app can declare extra HTTP endpoints that `referia serve` hosts
beside the ordinary review pages. Those endpoints are reachable on the
default localhost bind. Review-page routing still serves `_referia.yml`
and markdown configs. Extra endpoints are an explicit app surface, not
an implicit side effect of a review config.

The default serve bind stays local. Request logs for extra endpoints do
not record query strings that can carry secrets such as OAuth codes.

**Why this matters**: User-oriented convenience lets an app finish a
browser dance on the same local server the operator already runs.
Explicit/implicit separation keeps that surface declared, ordered, and
distinct from review routing.

**Who benefits**: App authors who need a localhost callback; operators
who already run `referia serve --root`; reviewers of the web security
surface.

## Acceptance Criteria

- [ ] An app can declare extra HTTP endpoints that `referia serve` hosts
- [ ] Those endpoints respond on the default `127.0.0.1` bind
- [ ] Existing review URLs and root/permalink routing still serve configs
- [ ] Extra endpoints are not captured by the root config catch-all
- [ ] Default serve bind remains localhost
- [ ] Logs for extra endpoints omit query strings that can carry secrets
- [ ] Apps that declare no extra endpoints behave as they do today

## Notes

HOW: [CIP-0042](../cip/cip0042.md). This requirement does not prescribe
Google OAuth or any one callback path.

## References

- Related tenets: user-oriented-convenience, explicit-implicit-separation
- REQ-000B (web security surface)
- REQ-0009 (multi-config web hosting)
- CIP-000C, CIP-000E, CIP-0022

## Progress Updates

### 2026-12-26

Requirement drafted as Proposed with CIP-0042.
