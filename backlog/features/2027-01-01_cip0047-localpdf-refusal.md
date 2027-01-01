---
id: "2027-01-01_cip0047-localpdf-refusal"
title: "Refuse files that are not PDFs in localpdf"
status: "Proposed"
priority: "Low"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0047"]
owner: "Neil D. Lawrence"
dependencies: ["2027-01-01_cip0047-localpdf-warning", "2027-01-01_cip0047-localfile-docs"]
tags:
- backlog
- documents
- web
- localpdf
---

# Task: Refuse files that are not PDFs in localpdf

## Description

One release after the warning, `localpdf` stops showing files that are not PDFs. This task is step
7 of CIP-0047, and has its own pull request.

**Do not start this until a release that contains the warning has been made.**

## Acceptance Criteria

- [ ] A release with the warning has been published
- [ ] It is settled how an entry that fetches missing files moves to `localfile` (step 6 of CIP-0047)
- [ ] The file is not shown or served, and the panel gives the reason and names `localfile`
- [ ] `referia check` still reports the entry
- [ ] The configs known to use `localpdf` for other files have been moved
- [ ] The documentation and release notes say what changed, and no longer say "a later release"

## Implementation Notes

The last tagged release is `v0.1.0`, and `pyproject.toml` says 0.2.0. Anybody who runs referia from
`main` would see both steps without a release between them. Agree how long the warning
should last when this task starts.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.
