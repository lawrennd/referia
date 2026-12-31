---
id: "2026-12-31_check-run-can-be-recreated"
title: "Check from its record whether a run can be recreated"
category: "features"
status: "Proposed"
priority: "Medium"
created: "2026-12-31"
last_updated: "2026-12-31"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-31_run-records-store-full-paths"
  - "2026-12-30_study-code-changes-not-noticed"
related_cips:
  - "0030"
  - "002E"
---

# Task: Check from its record whether a run can be recreated

## Description

`run.yml` records a run's study commit, package versions, parameters and stage files, but
nothing reads them back to ask whether the run could be made again. A gap in the record is
therefore noticed only when somebody needs it, and by then it cannot be filled.

Add a command that reads a run's record, compares it with the study as it is now, and says
what matches, what differs and what was never recorded. It makes no external calls and
changes nothing.

What the record holds today (checked 2026-12-31):

| Needed to recreate a run | In the record? |
|---|---|
| Study commit | Yes, but if there were uncommitted changes it does not say what they were |
| Stage files | Path only, and it is a full path that fails on another machine |
| Parameters, as loaded | Yes |
| Package versions | `referia`, `lynguine` and `vongole` only |
| The study's own code | No. Proposed in `2026-12-30_study-code-changes-not-noticed` |
| Contents of the input stores | No. Variants keep input hashes in their manifest, but primary runs do not |
| Contents of the outputs | No, so a second run has nothing to be compared with |
| Options | `refresh` and `allow_partial`, but not the compute profile, candidate paths or accepted checks |
| Function settings, prompt hash and model version | Yes, for each row, but only for the latest run of that row |

## Acceptance Criteria

- [ ] Given a run id, the command reports each item above as matching, different or not recorded
- [ ] Something not recorded is never reported as matching
- [ ] It works on a copy of the study at another path or on another machine
- [ ] A run made with uncommitted changes is reported as such, even when the commit matches
- [ ] Stages that call an LLM or another outside service are named as not exactly repeatable
- [ ] New runs record hashes of the stage files, input stores and outputs, and the missing options
- [ ] Older records can be checked, with the gaps shown
- [ ] It exits with a different status when something differs or is missing, so a script can use it

## Implementation Notes

- **Two different questions.** This task asks whether everything needed is still there. Running
  the stages again and comparing the outputs is a later step. That would have to run in a
  separate folder, and it costs money where a stage makes paid calls.
- **LLM replies** are not reproducible in general (CIP-0030). The most to expect is the same
  prompt, settings and model version, or the same cached reply.
- **Hashes.** Part 1 of CIP-002E designs the file hashes and the comparison that this command
  needs, shared with variant freshness. Wait for that CIP to be accepted. The hashes in its
  Part 2 are of values, for each row, and answer a different question.
- **Snapshots** hold file hashes from before a run, which may supply earlier inputs or outputs.
- The command is step 5 of Part 1 there, as `referia check-run`.

## Related

- Requirement: REQ-0021
- CIP: 0030 (run records), 002E (input and output hashes)
- Backlog: `2026-12-31_run-records-store-full-paths`, `2026-12-30_study-code-changes-not-noticed`

## Progress Updates

### 2026-12-31

Task created with Proposed status.
