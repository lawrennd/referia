---
id: "2027-01-01_shell-injection-opening-files"
title: "File names and URLs from review data are run by the shell when opened"
status: "Completed"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "bugs"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- security
- notebook
- documents
---

# Bug: File names and URLs from review data are run by the shell when opened

## Description

The notebook opens files and web pages with the macOS `open` command. The methods that do this in
`referia/system.py` put the name inside a command string and pass it to a shell:

```python
os.system(f"open --background \"{filename}\"")
```

Double quotes do not stop a shell from running `$(...)` or backticks, and a double quote in the name
ends the quoting. With `open` replaced by a harmless stub, viewing a file named
`report$(touch INJECTED).html` created the file `INJECTED`.

File names and parts of URLs come from the review data. Referia is used to review files that other
people submit, so a submitted file could run commands as the reviewer when it is opened.

These methods are affected:

- `open_localfile`, `open_directory`, `open_markdown`, `open_python`, `open_docx`, `open_ipynb`,
  `open_pdf` and `open_video`, which serve `localpdf` and the other file settings, `editpdf`, and
  documents that referia creates
- `open_url`, which serves `urls`. The `browser` setting went into the same string.

`pdf_extract_comments` in `referia/util/text.py` has the same fault. It runs `pdfannots` on a file
name through a shell.

A relative name that starts with `-` was a smaller fault: the program read it as an option.

## Acceptance Criteria

- [x] `referia/system.py` and `pdf_extract_comments` pass no data to a shell.
- [x] Names and URLs holding `$(...)`, backticks or double quotes reach the program unchanged.
- [x] A name that starts with `-` is opened as a file, not read as an option.
- [x] Files and pages still open in the background, in the same programs as before.
- [x] A failure of `open`, or its absence, does not raise an exception.
- [x] Tests cover each of these without opening a real program.
- [x] Merged to `main`.

## Implementation Notes

- One helper, `_open_in_background`, calls `subprocess.run` with a list of arguments and no shell.
  All the methods above use it.
- `--` goes before the name or URL, so that `open` and `pdfannots` read no options after it.
- `open` prints its own error when it fails. The helper also logs a warning.
- If `pdfannots` is not installed, `pdf_extract_comments` now raises the `ComputeError` that its
  code already intended. Before, it failed later because the output file was missing.

The rest of `referia/` was searched for `os.system`, `os.popen` and `shell=True`. There are no other
uses. `copy_file` extracts PDF pages through `pypdftk.get_pages`, which uses a list of arguments.
Other `pypdftk` functions, such as `fill_form` and `compress`, do use a shell, but referia does not
call them.

## Related

- CIP: none. CIP-0047 (`localfile`) opens more types of file through these methods, but does not
  depend on this fix
- Bug: `2027-01-01_web-record-document-unsandboxed-html`, the matching risk in the web app

## Progress Updates

### 2027-01-01

Found while adding `localfile` to the notebook (CIP-0047). The fault is older than that work.

### 2027-01-01 (fix)

Added the helper and tests on the branch `shell-open-fix`.

### 2027-01-01 (merged)

Merged in PR 235.
