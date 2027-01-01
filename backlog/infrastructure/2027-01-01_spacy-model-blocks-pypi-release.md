---
id: "2027-01-01_spacy-model-blocks-pypi-release"
title: "Load the spaCy model when it is needed, so that referia can go on PyPI"
status: "In Progress"
priority: "High"
created: "2027-01-01"
last_updated: "2027-01-01"
category: "infrastructure"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- packaging
- pypi
- release
---

# Task: Load the spaCy model when it is needed, so that referia can go on PyPI

## Description

Two things in the package's requirements stop a release of referia 0.2.0:

- **The spaCy model is installed from a web address.** PyPI refuses packages that depend
  on one, and the model is not on PyPI. `referia/util/text.py` loads the model when it is
  imported, so without it even `import referia` fails. Only `word_count`,
  `sentence_split`, `named_entities` and `text_summarizer` use it, and nothing else in
  referia calls them.
- **lynguine has no minimum version.** An install could use lynguine 0.1.2, which does not
  work with current releases of python-liquid.

## Acceptance Criteria

- [x] The built package depends on no web address
- [x] referia imports, and its command runs, without the model
- [x] The four functions say how to install the model if it is missing
- [x] The package requires lynguine 0.2.0 and vongole 0.1.0a13, or later
- [x] `uv sync` in a clone, and CI, still install the model
- [x] The README and installation guide say who needs the model, and how to get it

## Implementation Notes

The model moves to the dependency group `spacy-model`, which uv installs by default.
Groups are not part of the built package.

## Progress Updates

### 2027-01-01

Task created, and done on the branch `fix/spacy-model-packaging`.
