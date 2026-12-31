---
id: "0021"
title: "An analyst can tell what a result was made from, and whether it could be made again"
status: "Proposed"
priority: "Medium"
created: "2026-12-31"
last_updated: "2026-12-31"
related_tenets:
  - "explicit-implicit-separation"
  - "document-centric-management"
  - "pragmatic-automation"
stakeholders:
  - "analysts running a study"
  - "co-authors and reviewers checking a study's results"
  - "readers who rely on published results"
tags:
  - pipeline
  - provenance
  - reproducibility
---

# REQ-0021: An analyst can tell what a result was made from, and whether it could be made again

> **Remember**: Requirements describe **WHAT** should be true (outcomes), not HOW to achieve it.

## Description

For any run of a study, an analyst can find out what it used: the data, settings, code and
software. They can then ask whether all of that is still there and unchanged. The answer
names anything that has changed, has gone, or was never recorded.

This works after the study has moved on, and for somebody else with a copy of the study on
another machine.

Some steps, such as those that call an LLM, cannot be repeated exactly. The analyst is told
which these are, so that nobody expects the same output from them.

**Why this matters**: *Explicit-implicit separation*: what a result depends on should be
stated, not assumed from the files that happen to be there. *Document-centric management*: a
study's results are only as trustworthy as the link back to its sources. *Pragmatic
automation*: checking a record costs nothing, while finding out by running everything again
can take hours and cost money. What is not recorded at the time cannot be recovered later.

**Who benefits**: Analysts returning to a study, or answering a question about a published
number; co-authors and reviewers who need to check it; readers who rely on it.

## Acceptance Criteria

### What a run used

- [ ] For any run, an analyst can see which data, settings, study code and software versions it used, and what it produced
- [ ] This holds in the same way for the primary run and for variants
- [ ] The record of a run is not changed by later runs
- [ ] Changes that had not been committed when the run was made are shown as such

### Whether it could be made again

- [ ] An analyst can ask whether what a run used is still there and unchanged, and is told what differs, what is missing and what was never recorded
- [ ] Something that was not recorded is never reported as unchanged
- [ ] The check gives the same answer for an identical copy of the study in another folder or on another machine
- [ ] The check changes nothing in the study and makes no outside calls
- [ ] Steps that cannot be repeated exactly are named
- [ ] An analyst can tell a result that has since been replaced from one that has been altered

### Sharing the record

- [ ] A run's record can be shared without revealing the study's text, any keys, or the folders of the machine that made it
- [ ] The person who launched a run can be shown under a name of their choosing

### Later

This is wanted, but need not be met by the first implementation. It must not rule it out.

- [ ] An analyst can run an old run again, apart from the study's present results, and see how the two compare

## Notes

**Current is not the same as recreatable.** REQ-001E asks whether a result is up to date with
the study as it is now. This requirement asks whether a particular run, perhaps an old one,
could be made again. A result can be out of date and still be recreatable.

**Recreatable is not the same as correct.** The same inputs and code can give the same wrong
answer.

**What can be promised.** The record can show that a file has changed, but does not keep the
earlier version. Keeping it is the job of git and of snapshots.

Who launched a run is covered by REQ-001C.

## References

- **Related Tenets**: explicit-implicit-separation, document-centric-management, pragmatic-automation
- **Related Requirements**: REQ-0010 (chained pipelines), REQ-0011 (store status), REQ-001C (who edited or launched), REQ-001E (pipeline state)

## Progress Updates

### 2026-12-31
Drafted while revising CIP-002E. Runs were being recorded, but nothing read the records back,
and no requirement said that a run could be checked or recreated.
