---
id: "2026-12-30_study-code-changes-not-noticed"
title: "A variant stays \"current\" after the study's own compute code changes"
status: "In Progress"
priority: "High"
created: "2026-12-30"
last_updated: "2026-12-30"
category: "bugs"
related_cips: ["002A", "002E", "002F", "0030"]
owner: "Neil Lawrence"
dependencies: []
tags:
- backlog
- provenance
- variants
- freshness
- candidates
---

# Task: Record a digest of the study's own code, and use it in variant freshness

## Description

A study can keep its own compute functions in `_compute/` (CIP-002A). They often import
helpers from elsewhere in the study, such as `analysis/`. If this code changes, nothing in a
run's record or a variant's state shows it.

- **Freshness.** `_shared_inputs` in `referia/assess/variants.py` tracks a stage's config, the
  stores it reads and its parameters. It does not track code.
- **Run records.** `run.yml` holds the study's commit and whether there were uncommitted
  changes. It does not say which files had changed, or what was in them.
- **Row records.** These hold the version that a function declares. A person has to remember to
  raise it, and it does not cover helpers.

**Reproduced on 2026-12-30** with a synthetic study. One stage calls a candidate in
`_compute/tag.py`, which uses a helper in `analysis/tags.py`.

| After running the variant, then editing | Reported | Should be |
|---|---|---|
| The helper, so that results would differ | `current` | `out_of_date` |
| The candidate itself | `current` | `out_of_date` |

This matters most where a study does its analysis in its own code. In `dods-pub-dialogue`, 23
of the 30 functions named in its pages are candidates.

## Acceptance Criteria

Recording:

- [x] `run.yml` lists each study source file that the run's candidates depend on, with its SHA-256, and a digest for each candidate used
- [x] Runs from the command, `RunButton` and page buttons all record it
- [x] The digest follows imports between modules in the study, including imports inside functions
- [x] Paths are relative to the study, and no source text is stored
- [x] A run in a variant folder records the primary study's code, which is what it uses
- [x] If the code changes while a run is in progress, the stages affected are not marked current

Freshness:

- [x] Editing a candidate, or a helper it imports, makes the variant stages that use it `out_of_date`, and the reason names the file
- [x] Stages that do not use the changed code keep their state, apart from those that follow a stage that is rerun, as now
- [x] Candidates named in `function_args` are included
- [x] This applies to stages that make external calls too
- [x] A stage recorded before this change is not reported `out_of_date` only because it has no digest
- [x] `referia variants` text and JSON output, and the web listing, agree
- [x] Studies with no candidates report the same states as before
- [x] Both cases in the table above are tests, and they fail without the fix

## Implementation Notes

- **Work out the digest for each function, not for the whole folder.** One digest of `_compute/`
  would mark every stage out of date after any edit, including stages that make paid calls.
- **Do not name `analysis/` in referia.** It is one study's choice of folder. Following imports
  within the study root finds it.
- `_compute/__init__.py` usually imports every candidate. Following it would link every function
  to all the code, so leave out a parent package's `__init__` unless a name is imported from it.
- `vongole/evidence/digest.py` already does this for vongole and lynguine, by parsing source
  without importing it. It accepts only those two packages. vongole CIP-000F will need the same
  for organisations' packages, so extending it may be better than a second copy here.
- Row records need no new field. Each has a `run_id`, which leads to the digests in `run.yml`.
- `_changed_inputs` already handles an input that an older record lacks: it counts as changed
  only if the file was modified after that run started. The same rule suits source files.
- Branch `cip0045-reused-results` changes the same functions in `variants.py`. Start after it
  merges.

**What a digest does not show:**

- It shows that code differs, but cannot recover the old code. That needs a commit.
- It does not cover installed packages, imports built at run time, or data files that the code
  opens itself.
- A change to a comment counts as a change.
- The primary run has no freshness (CIP-0045), so only its record improves.

## Decision

Agreed on 2026-12-30: **a code change marks a stage `out_of_date` even if the stage makes
external calls**, and even if the edit was cosmetic. This task only reports state and starts
nothing.

Bringing such a stage up to date costs money, so two other plans need to allow for this:

- CIP-002E proposes that a run skips such a stage, with a warning, unless the function's
  declared version changes. That rule would decide what a run recomputes, not what is reported.
- CIP-0045's proposed `--not-current` would refresh these stages, so it needs to show the cost
  first.

## Related

- CIP: 002A, 002E, 002F, 0030
- CIP-002E (Proposed) plans to hash candidate source when deciding what to skip. It should use
  the digest from this task, so that skipping and freshness cannot disagree.
- `2026-12-27_row-records-wrong-function-version` records the version a candidate declares.

Not part of this task: `study.dirty` in `run.yml` is true whenever a study does not ignore
`.referia-run/`, because that folder is untracked. The flag then says nothing about the code.

## Progress Updates

### 2026-12-30

Found while checking how far results from a study pipeline can be verified. Reproduced on branch
`cip0045-reused-results`, at `29bd206`.

Accepted, and fixed on branch `study-code-freshness`. vongole follows the imports, on its branch
`study-source-digests`, which has to merge first; `uv.lock` here then needs the new vongole.

- A stage's record holds the files that its code came from, so freshness only compares their
  digests. Which files a function uses cannot change unless one of them does.
- Every function that a stage's configuration names counts, including those that only draw
  something.
- The digests are of the versions that the process loaded. A helper edited while a process runs
  goes on being used, and is recorded, as it was.
- Records made before this change hold no code. For those, a file counts as changed if it was
  modified after the run. A git checkout also sets that time, so a stage can be reported out of
  date when only the time differs. Candidates are looked for in `_compute` only.
- `run.yml` holds the files under each stage, since code can change between two stages.
