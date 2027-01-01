---
id: "2027-01-01_cip0047-localfile-notebook"
title: "Open localfile entries in the notebook"
status: "Proposed"
priority: "Medium"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "features"
related_cips: ["0047"]
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- documents
- notebook
- localfile
---

# Task: Open localfile entries in the notebook

## Description

The notebook opens the files named by `localpdf` and four similar settings. Add `localfile`, so
that a config works in both places. This task is step 3 of CIP-0047.

## Acceptance Criteria

- [ ] `localfile` entries are opened in the notebook, including `temp_file` and lists of files
- [ ] `localpdf`, `localdocx`, `localvideo`, `localipynb` and `localdirectory` work as before
- [ ] A setting with one entry that is not in a list works
- [ ] Tests cover this without opening any program

## Implementation Notes

`Sys.view_files` in `referia/system.py` joins the settings into one list and passes each entry to
`view_file`, which already chooses a program by extension. It has no tests now. It uses `+=` with
the config's value, which goes wrong when that value is a single entry and not a list.

## Related

- CIP-0047

## Progress Updates

### 2027-01-01

Task created with Proposed status.
