---
id: "001F"
title: "What a person can do, and what it can cost, stays within what they have been allowed"
status: "Proposed"
priority: "Medium"
created: "2026-12-28"
last_updated: "2026-12-28"
related_tenets:
  - "pragmatic-automation"
  - "explicit-implicit-separation"
  - "user-oriented-convenience"
stakeholders:
  - "operators hosting a shared review"
  - "reviewers and analysts"
  - "whoever pays for LLM usage"
tags:
  - web
  - permissions
  - cost
  - llm
---

# REQ-001F: What a person can do, and what it can cost, stays within what they have been allowed

> **Remember**: Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

On a shared review, the operator decides what each person may do to a study, and what their
actions may cause outside it, such as sending data to another service or spending money.
What an action may cause is judged by the work it would do, including every step it sets
off, and not by which button started it.

Permission can end. It may have a date, or a limit that gets used up, and it may end while
work is in progress. When that happens the work stops without losing what is finished, and
the person is told why.

Anyone responsible for the cost can see what was used, by which work, and who started it.

Someone working alone on their own machine needs to set up none of this.

**Why this matters**: *Pragmatic automation* asks for tools that are cost-effective, with
people in control. One click can start thousands of paid calls. *Explicit-implicit
separation*: what an action may cause should be stated, not discovered from a bill.
*User-oriented convenience*: limits should not get in the way of work that needs none.

**Who benefits**: Operators who share a study; reviewers, who can act without worrying about
causing a cost by accident; whoever pays for the calls.

## Acceptance Criteria

### Permission

- [ ] An operator can set, for each person and study, whether they may read it, change values, or rewrite whole stages
- [ ] An operator can set, for each person and study, which outside effects their actions may cause, including paid calls, generative AI and data leaving the machine
- [ ] An action is allowed only if everything it would set off is allowed
- [ ] Work whose effects are not known is never treated as having none
- [ ] Someone without permission for paid calls can still do everything that needs none
- [ ] Reading a study never causes an effect the reader is not allowed to cause
- [ ] A study's own pages cannot give anyone more permission
- [ ] A refusal says what was not allowed and which step needed it

### When permission ends

- [ ] A change to someone's permission also affects work they already have in progress
- [ ] Work stopped for this reason keeps what it had finished, is not shown as failed, and can be continued once permission is restored

### Cost

- [ ] For any paid call, an operator can find out who started it, which work it belonged to and how much it used
- [ ] Usage that is not known is shown as not known, never as zero

### Later

These are wanted, but need not be met by the first implementation. It must not rule them out.

- [ ] Permission can be given until a date
- [ ] A person can have a spending limit, and can see how much of it is left
- [ ] Work done at the same time cannot exceed a limit by more than what is already under way
- [ ] A person can tell whether their own limit or the provider's was reached

### Working alone

- [ ] A single user on their own machine can do everything they can do now, with nothing to set up

## Notes

**Permission is not policy.** This requirement is about what each person may do. A rule that
applies to everyone, such as "no generative AI in this study", is covered by vongole
REQ-0006. Both must be satisfied.

**Permission is not confirmation.** Someone allowed to make paid calls should still see how
many a run will make before it starts (REQ-001E).

**Where this applies.** Permissions and limits are for a referia server that several people
use through the browser. The command line belongs to the operator, or to someone working
alone, and is not limited. Anyone else with command-line access to the server is outside this
requirement: the operator controls that through the machine's own accounts, and by keeping the
API key readable only by the account that runs referia.

Signing in and knowing who someone is are needed for this, but are covered by REQ-001C and
REQ-000B.

## References

- **Related Tenets**: pragmatic-automation, explicit-implicit-separation, user-oriented-convenience
- **Related Requirements**: REQ-000B (secure web surface), REQ-001C (concurrent reviewers), REQ-001E (pipeline state and control), REQ-0004 (declarative LLM compute)
- **External**: [vongole REQ-0006](https://github.com/lawrennd/vongole/blob/main/requirements/req0006_attested-compute-properties.md), properties of a pipeline's compute

## Progress Updates

### 2026-12-28
Drafted while revising CIP-0038, whose existing requirements cover identity and attribution
but not permissions or cost.
