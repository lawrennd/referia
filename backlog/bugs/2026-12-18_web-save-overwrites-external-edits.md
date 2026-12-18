---
id: "2026-12-18_web-save-overwrites-external-edits"
title: "referia serve: Save overwrites edits made to the data file outside the server"
status: "Proposed"
priority: "High"
created: "2026-12-18"
last_updated: "2026-12-18"
category: "bugs"
related_cips: []
owner: "lawrennd"
dependencies: []
tags:
- backlog
- bugs
- web
- data-loss
---

# Task: Save in `referia serve` overwrites external edits to the data file

## Description

A running `referia serve` holds each review's data in a cached `WebReviewer`.
The cache is invalidated only when the `_referia.yml` mtime changes
(`_get_cached_reviewer` in `referia/web/routes.py`). It does not notice when
the input or output data files change on disk.

When a script rewrites the output file while the server is running, the next
Save in the browser writes the server's stale in-memory copy of the whole file
back, silently reverting the script's changes. Rows the reviewer did not touch
are reverted along with the ones they did.

Observed in the CST AI/ML UTO review (`applications/2026-12-17_cst-aiml-uto`):

1. The server loaded `info/pdfpages.yml` (270 candidate rows of CV/research/
   teaching page ranges).
2. `scripts/suggest_cv_pages.py` wrote CV ranges for 13 rows to that file.
3. The reviewer edited two of those rows in the pdfpages form and saved.
4. The save rewrote the file from the server's copy. The other 11 rows
   returned to their pre-script values (CV first page 0), with no error and no
   warning.

The reviewer's own edits survived; the external changes did not. The loss is
easy to miss because the file is well-formed and the form shows the values the
server believes are current.

## Acceptance Criteria

- [ ] Before writing an output file, Save detects that the file changed on disk
      since it was loaded (mtime and/or content hash recorded at load).
- [ ] On a detected change, Save does not silently overwrite. Either it merges
      (reload the file, re-apply only the cells the reviewer edited, then
      write), or it refuses with a clear message offering a reload.
- [ ] Rows and columns the reviewer did not edit are never reverted by a save.
- [ ] A test covers: load, modify the file externally, edit one cell via the
      web API, save, and assert the external change is still present.
- [ ] Behaviour is documented, including what happens when the external edit
      and the reviewer's edit touch the same cell.

## Implementation Notes

- Record the output file's mtime (and ideally a hash) when the store loads;
  compare in the save path before writing.
- Merge on save is preferable to refusing: reviewers are often looking at one
  row while a script updates others. Writing only changed cells onto a fresh
  read of the file fits the existing immutable-input / mutable-output split.
- A related but separate gap: the reviewer cache ignores data-file mtime for
  reads, so after an external edit the form shows stale values until the config
  file is touched or the server restarts. A data-file mtime check in
  `_get_cached_reviewer` would fix both.
- Per the infrastructure/application split, the file-level change detection
  probably belongs in lynguine's store layer; the web save path and the user
  message belong in referia. Raise a lynguine backlog item if the store layer
  is where the fix lands.

## Related

- Code: `referia/web/routes.py` (`_get_cached_reviewer`)
- Workaround used meanwhile: stop `referia serve` before running scripts that
  write a review's output file.

## Progress Updates

### 2026-12-18

Task created with Proposed status after the CST AI/ML UTO page-range incident
above.
