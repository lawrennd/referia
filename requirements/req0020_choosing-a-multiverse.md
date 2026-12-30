---
id: "0020"
title: "An analyst can choose which analyses a multiverse contains, and see how they relate"
status: "Proposed"
priority: "High"
created: "2026-12-29"
last_updated: "2026-12-29"
related_tenets:
  - "user-oriented-convenience"
  - "explicit-implicit-separation"
  - "pragmatic-automation"
stakeholders:
  - "analysts designing or running a multiverse"
  - "readers who rely on a study's results"
tags:
  - web
  - multiverse
  - variants
  - parameters
---

# REQ-0020: An analyst can choose which analyses a multiverse contains, and see how they relate

> **Remember**: Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

A multiverse repeats a study under different analysis choices, such as the prompt or the
number of clusters, to see whether its findings hold. An analyst can decide which choices
vary, which values each one takes, and which combinations are left out. They can do this in
the browser, for any study, and see what the decision would mean before making it.

They can also see the multiverse itself: where the choices divide the analysis, which
combinations result, and which work those share.

What was chosen is part of the result. Anyone reading the study can tell which analyses were
included, and whether any were added or dropped after results existed.

**Why this matters**: *User-oriented convenience*: the design of a multiverse should not be
spread over several files, or fixed in code. *Explicit-implicit separation*: a robustness
claim means little unless readers can see what was varied and what was not. *Pragmatic
automation*: one more value can add hours of work and many paid calls, so its cost should be
clear first.

**Who benefits**: Analysts designing a robustness check; co-authors and reviewers who need to
judge it.

## Acceptance Criteria

### Choosing

- [ ] An analyst can choose which of a study's parameters vary and which are held fixed
- [ ] For each parameter that varies, they can choose its values, including values not used before
- [ ] They can leave out particular combinations and say why
- [ ] The primary analysis is always included, and choosing never changes its settings
- [ ] A study can do this for its own parameters without any change to referia
- [ ] A choice that cannot be run, such as an unknown parameter, is refused with the reason

### Knowing what it means

- [ ] Before confirming, the analyst sees how many analyses there will be, which are new, and which existing results would go out of date
- [ ] They see what the new analyses will cost in external calls, and whether each figure is exact, estimated or unknown
- [ ] Choices that are never combined with each other are not counted as if they were
- [ ] Choosing never starts a run or deletes a result

### Seeing the multiverse

- [ ] An analyst can see where the choices divide the analysis, and the combinations that result
- [ ] They can see which results are shared between combinations
- [ ] They can see the state of each combination, and it agrees with the state shown elsewhere
- [ ] The same information is available without relying on colour or a pointer

### Trusting the result

- [ ] The analyses that are run, and those a summary expects, always come from the same set of choices
- [ ] A summary is not shown as complete while a chosen analysis is missing or out of date
- [ ] A reader can see which choices and values were included, and which combinations were left out and why
- [ ] Choices made after results existed can be told apart from those made before

### Fit with the rest of referia

- [ ] Choices can also be written and read as plain text, and an edit made that way is never silently overwritten

## Notes

Referia can tell whether results existed when a choice was made. It cannot tell whether
anyone had read them, and does not claim to.

This requirement covers deciding what the multiverse contains. Running it and following its
progress are covered by REQ-001E. Who may change the choices on a shared server is covered by
REQ-001F. What the findings mean remains the job of the study's own page.

## References

- **Related Tenets**: user-oriented-convenience, explicit-implicit-separation, pragmatic-automation
- **Related Requirements**: REQ-001E (pipeline state and control), REQ-001F (permissions and spending), REQ-0010 (chained pipelines), REQ-0015 (formats analyses, which defers its multiverse)

## Progress Updates

### 2026-12-29
Drafted after comparing the multiverse pages of two studies. One had no graph and no way to
choose on the page. The other had both, but its choices were fixed in referia's code.
