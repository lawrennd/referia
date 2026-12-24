---
id: "2026-12-24_compress-closed-cips"
title: "Compress the remaining closed CIPs into the Sphinx docs"
status: "Proposed"
priority: "Low"
created: "2026-12-24"
last_updated: "2026-12-24"
category: "documentation"
related_cips: ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "000A", "000D", "000E"]
owner: "lawrennd"
dependencies: []
tags:
- backlog
- documentation
- compression
---

# Task: Compress the remaining closed CIPs into the Sphinx docs

## Description

Twelve CIPs are Closed but have not been compressed into the formal
documentation. CIPs 0001–0009 have no `compressed` field at all, and
000A, 000D and 000E have `compressed: false`.

| CIP | Title |
|-----|-------|
| 0001 | Standardization of Test Methods for Compute Class |
| 0002 | Refactoring Compute Class Inheritance Structure |
| 0003 | Comprehensive Documentation Standardization and Sphinx Integration |
| 0004 | Enhanced Sphinx Documentation for Objects |
| 0005 | Fix Mapping Initialization Timing Conflict with lynguine |
| 0006 | LLM Integration for Compute Framework |
| 0007 | Append Mode for Compute Operations |
| 0008 | Conversational Context for LLM Functions |
| 0009 | Template Expansion System for Referia Interfaces |
| 000A | Migration from Excel to YAML for referia data files |
| 000D | LangChain 1.x Migration for LLM Integration |
| 000E | Web Layer Security Hardening for CodeQL Findings |

CIP-0028 and CIP-0029 were compressed first, as a pilot, into
`docs/inheritance.rst` and `docs/modules/assess.rst`. The targets for each kind
of content are set in `.vibesafe/documentation.yml`.

Several of these CIPs have since been superseded: 0002's inheritance
structure by CIP-0029, and parts of 0006 and 0008 by later LLM work. For a
superseded CIP, compression means checking that the docs describe the current
behaviour, not the behaviour the CIP introduced.

## Acceptance Criteria

- [ ] Each of the twelve CIPs has its lasting content in the docs, or a note
      in the CIP that the content was superseded and where the current
      behaviour is documented
- [ ] Each CIP has `compressed: true` in its frontmatter
- [ ] `make -C docs html` adds no new warnings
- [ ] `docs/llm_integration.md` and `docs/llm_pdf_review.md` no longer link
      to `../cip/` files, which Sphinx cannot resolve

## Implementation Notes

- Work in groups: compute and inheritance (0001, 0002, 0005, 0007); docs
  tooling (0003, 0004); LLM (0006, 0008, 000D); interfaces and data (0009,
  000A); web security (000E).
- Backlog task `2026-10-18_align-compute-docs-vongole-intent` covers some of
  the same compute pages; do the two together.

## Related

- CIPs: 0001–0009, 000A, 000D, 000E
- Pilot: CIP-0028, CIP-0029

## Progress Updates

### 2026-12-24

Task created with Proposed status after the CIP-0028/0029 pilot.
