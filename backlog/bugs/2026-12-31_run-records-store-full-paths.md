---
id: "2026-12-31_run-records-store-full-paths"
title: "Run records store full paths, which can reveal a user name"
category: "bugs"
status: "Completed"
priority: "Medium"
created: "2026-12-31"
last_updated: "2026-12-31"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "0030"
  - "0038"
---

# Task: Run records store full paths, which can reveal a user name

## Description

Each `_runs/<run_id>/run.yml` holds full paths from the machine that made the run. These
often include the user's home folder, and so their user name. CIP-0030 proposes committing
`run.yml`, so a public study would publish them. Setting `REFERIA_ACTOR` changes only
`launched_by`, not these paths.

**Reproduced on 2026-12-31** by running a synthetic study:

| Field in `run.yml` | Holds | Should hold |
|---|---|---|
| `study.root` | Full path of the study | Its path within the git repository, which locates it together with `commit` |
| `stages[].path` | Full path of the stage file | Path relative to the study |
| `primary_root` (variant runs only, seen in the code) | Full path of the primary study | Path relative to the variant |

Full paths also fail on any other machine, so they cannot be used to check whether the run
could be recreated (`2026-12-31_check-run-can-be-recreated`). The replacements must be good
enough for that: the paths are to be corrected, not removed.

## Acceptance Criteria

- [x] A new `run.yml` holds no full path in these three fields, for command line, `RunButton`
      and page runs, and for a variant's run
- [x] In a copy of the study at another path, the recorded paths lead to the same files
- [x] A stage file outside the study root is recorded without its full path
- [x] Error messages saved in `error` and in button `errors` do not reveal the study's full path
- [x] Records made before this can still be read, and are not rewritten
- [x] The documentation says what a committed `run.yml` reveals, including `launched_by`, and
      how to use `REFERIA_ACTOR` to give a pseudonym

## Implementation Notes

- The fields are written in `RunRecord.__init__` and `RunRecord.stage_started`
  (`referia/assess/run_record.py`), and in `execute_run` (`referia/assess/pipeline_run.py`).
- A search of `referia` found nothing that reads these three fields back from `run.yml` today.
  Check studies' own code before changing them.
- A variant's own manifest also has a `primary_root`, which is read in several places. Leave
  that one alone: `_variants/` is meant to be ignored by git.
- `.referia-run/status.json` holds full paths too, and `runner.py` compares against them. It
  describes the current machine and should not be committed, so it is not part of this task.
- Stage `parameters` are copied from the study's own files, so any paths there are the
  author's choice.

## Related

- Requirement: REQ-0021 (sharing the record)
- CIP: 0030 (open question 1, whether to commit `_runs/`), 0038 (`launched_by`)
- Backlog: `2026-12-27_cip0038-run-launched-by`, `2026-12-31_check-run-can-be-recreated`

## Progress Updates

### 2026-12-31

Task created with Proposed status.

Fixed on branch `run-record-paths`:

- `study.root` is the path within the git repository, `.` at its top, or empty outside git.
- `stages[].path` is relative to the study. A stage file outside it is recorded by name, marked
  `outside_study: true` as in CIP-002E.
- `primary_root` is relative to the variant.
- In `error`, button `errors` and check `problems`, paths in the study become relative, and
  those in the primary study or home folder start with `<primary>` or `~`. Other full paths in
  a message are left as they are, and the documentation says so.
- A search of the other repositories' Python and R code found nothing that reads `run.yml`.
