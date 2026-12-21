---
id: "2026-12-21_editpdf-extract-stale-after-range-change"
title: "editpdf extracts are not rebuilt after their page range changes"
status: "Proposed"
priority: "Medium"
created: "2026-12-21"
last_updated: "2026-12-21"
category: "bugs"
related_cips: ["000B"]
owner: "Neil D. Lawrence"
dependencies: ["2026-10-22_web-editpdf-serves-source-until-prepare"]
tags:
- backlog
- web
- documents
- pdf
- editpdf
---

# Bug: `editpdf` extracts go stale when `pages.first`/`pages.last` change

> Backlog tasks are DOING the work defined in CIPs (HOW).
> Linked CIP: 000B (web display). Related:
> `2026-10-22_web-editpdf-serves-source-until-prepare` (extraction on view).

## Description

An `editpdf` entry with `pages: {first: X, last: Y}` extracts that range into
`storedirectory` once. After that the copy is reused for good:

- `WebReviewer._resolve_editpdf_file` returns `dest` whenever `dest.is_file()`.
- `WebReviewer.ensure_edit_pdf` only calls `Sys.copy_file` when
  `not dest.is_file()`.
- Nothing records which range produced the copy.

If the range is corrected later, the reviewer keeps seeing the old pages.
The only fix is to find and delete the right file in `storedirectory` by hand.

This now matters more because ranges are soft-filled automatically. In the
MPhil 2026-27 panel review (`applications/panel/2026-27/mphil/pdfpages/`),
lynguine's `pdf_outline_ranges` precompute (`refresh: false`) fills twelve
first/last fields from PDF bookmarks. The workflow is to correct a misdetected
range in `pdfpages/`, e.g. when there is a third referee or an extra document.
Every correction leaves a stale extract behind.

### Constraint: the copy may be annotated

`editpdf` copies are intended for annotation, so blindly re-extracting
whenever the range differs could destroy a reviewer's notes. The fix has to
tell an untouched extract apart from one the reviewer has edited.

## Acceptance Criteria

- [ ] When an extract is created, the source path, first page, last page
      and the extract's hash (or mtime and size) are recorded, e.g. in a
      sidecar `dest.with_suffix(".pdf.json")` or a cache under
      `storedirectory`.
- [ ] On view or prepare, if the current range differs from the recorded
      range **and** the extract is unchanged since extraction, it is
      re-extracted silently.
- [ ] If the range differs **and** the extract has been modified (it has
      annotations), the extract is not overwritten. The UI shows a warning
      with an explicit "re-extract (discard annotations)" action; the old
      file is moved aside (e.g. `*.stale.pdf`), never deleted.
- [ ] A change to the source PDF itself (different mtime or hash) is treated
      the same way as a range change.
- [ ] Extracts with no sidecar, created before this change, keep today's
      behaviour (reused as-is) unless the user asks to re-extract.
- [ ] Jupyter `Sys.edit_files` follows the same rule, or the shared logic
      lives in one helper used by both paths.
- [ ] Tests cover: range change on an untouched extract (rebuilt); range
      change on an edited extract (kept, warned); no change (reused); a
      legacy extract without a sidecar (reused).

## Implementation Notes

- `_resolve_editpdf_file` and `ensure_edit_pdf` duplicate the destination
  naming; factor them into one helper that also does the staleness check.
- `Sys.copy_file` reads the range via `data.get_value_column(...)`. Return
  or record the ints it used so the sidecar matches what was extracted.
- Keep this independent of how ranges are produced (by hand or by
  `pdf_outline_ranges`); referia should only compare values.

## Related

- CIP: 000B
- Backlog: `2026-10-22_web-editpdf-serves-source-until-prepare`
- lynguine: `pdf_outline_ranges` (commit 6a356f2, branch `cip0014-pack-explode`)

## Progress Updates

### 2026-12-21

Task created with Proposed status, prompted by MPhil 2026-27 range soft-fill.
