---
id: "001E"
title: "An analyst can see the state of a study's pipeline and act on it from the web"
status: "Proposed"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
related_tenets:
  - "user-oriented-convenience"
  - "pragmatic-automation"
  - "explicit-implicit-separation"
stakeholders:
  - "analysts running a study or a multiverse"
  - "review authors"
  - "readers who rely on a study's results"
tags:
  - web
  - pipeline
  - multiverse
  - variants
  - progress
---

# REQ-001E: An analyst can see the state of a study's pipeline and act on it from the web

> **Remember**: Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

A study is a chain of stages. A multiverse repeats that chain in several branches: the
primary run and its variants. In one place in the browser, an analyst can see which
stages of which branches have results, which results can be relied on, and what is
running now. From the same place they can run what is missing or out of date, follow its
progress and stop it.

The display never claims more than is known. If referia cannot tell whether a result is
up to date, it says so.

**Why this matters**: *User-oriented convenience*: an analyst should not need to
remember commands or read files to find out where a study stands. *Pragmatic
automation*: runs can take hours and cost money, so people need to see the cost first and
stay in control. *Explicit-implicit separation*: a stale result that looks current can
reach a paper.

**Who benefits**: Analysts running a study with many branches; authors who return to a
study after a break; anyone deciding whether its results are complete.

## Acceptance Criteria

### Seeing the state

- [ ] For every branch and stage, an analyst can see whether there is a result and whether it is current, out of date, or of unknown currency
- [ ] For anything out of date, the analyst can see why, and what would need to be rerun
- [ ] An analyst can tell which results a branch made itself and which it shares with another branch
- [ ] A result is not shown as current when something it was made from has since changed, whichever branch that came from
- [ ] A failed or stopped run, and a check that did not pass, can be seen without reading a log
- [ ] Viewing the state changes nothing in the study

### Following a run

- [ ] A run in progress is shown with its branch, stage and rows done, however it was started
- [ ] Reloading the page, closing the browser or restarting the server does not lose sight of a run or stop it
- [ ] A run that ended without finishing is not shown as still running

### Acting

- [ ] An analyst can run a stage and those after it, a whole branch, or every branch that is not current
- [ ] Before anything runs, the analyst sees what will be recomputed, how many external calls it will make where that can be counted, and where it cannot
- [ ] Nothing runs without confirmation, and a run does not make more external calls than were confirmed
- [ ] An analyst can stop a run, including one covering several branches
- [ ] Another website open in the same browser cannot start or stop a run

### Fit with the rest of referia

- [ ] The same view works for a study with no variants, and no study has to write its own
- [ ] Other pages stay usable while the state is worked out or a run is in progress
- [ ] Everything the page can do can also be done from the command line

## Notes

This requirement covers operating a pipeline. Reporting what a multiverse found remains
the job of a study's own results page.

It does not cover choosing which analyses a multiverse contains (CIP-0023), editing
parameters, or who may start runs on a shared server (REQ-001C, CIP-0038).

## References

- **Related Tenets**: user-oriented-convenience, pragmatic-automation, explicit-implicit-separation
- **Related Requirements**: REQ-0010 (chained pipelines), REQ-0011 (store status), REQ-0018 (rolling batches), REQ-001C (concurrent reviewers)

## Progress Updates

### 2026-12-28
Drafted after reviewing the multiverse pages of two studies. Runs, stopping and variant
status existed separately; no requirement covered seeing and controlling them together.
