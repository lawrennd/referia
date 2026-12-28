---
id: "2026-12-28_dependabot-orjson"
title: "Hold orjson at 3.11.9 until a fixed release"
status: "In Progress"
priority: "High"
created: "2026-12-28"
last_updated: "2026-12-28"
category: "infrastructure"
related_cips: []
owner: "Neil D. Lawrence"
dependencies: []
tags:
- backlog
- security
- dependabot
- orjson
- llm
---

# Task: Hold orjson at 3.11.9 until a fixed release

## Description

Four Dependabot alerts affect orjson 3.13.0, the latest release. None has a fix.

| Alert | Severity | CVE | Affected versions | 3.11.9 affected |
|---|---|---|---|---|
| #181 | high | CVE-2026-111186 | 3.12.0 to 3.13.0 | no |
| #184 | medium | CVE-2026-111189 | 3.5.0 to 3.13.0 | yes |
| #185 | high | CVE-2026-111182 | 2.0.10 to 3.13.0 | yes |
| #186 | critical | CVE-2026-120506 | 3.10.6 to 3.13.0 | yes |

orjson comes from LangChain (`langsmith`, `langgraph-sdk`) in the `llm` extra.
referia does not call it, but `jupyter_client` uses it for kernel messages
whenever it is installed.

`langgraph-sdk` needs `orjson>=3.11.5`, so no permitted version clears all four.

## Acceptance Criteria

- [x] `uv.lock` resolves orjson to 3.11.9, which clears #181
- [ ] When a fixed release is out, remove the constraint in `pyproject.toml` and
  refresh the lock
- [ ] Alerts #184, #185 and #186 closed

## Implementation Notes

The hold is a `constraint-dependencies` entry under `[tool.uv]`. It applies to
this repo's lock only, not to people who install `referia[llm]` with pip.

Setting `Session.packer` and `Session.unpacker` to `json` in the local Jupyter
configuration keeps orjson out of kernel messages.

## Progress Updates

### 2026-12-28

Task created and orjson held at 3.11.9.
