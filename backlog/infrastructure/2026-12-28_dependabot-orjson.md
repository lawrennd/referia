---
id: "2026-12-28_dependabot-orjson"
title: "Replace orjson with a patched fork until a fixed release"
status: "In Progress"
priority: "High"
created: "2026-12-28"
last_updated: "2027-01-01"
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

# Task: Replace orjson with a patched fork until a fixed release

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
- [x] `uv.lock` has no orjson, which clears the other three
- [ ] Alerts #184, #185 and #186 closed
- [ ] Before 2027-05-31, when the fork's maintenance ends, return to a fixed
  orjson or find another replacement

## Implementation Notes

The replacement is [`meteorjson`](https://github.com/trailofbits/meteorjson),
a fork by Trail of Bits, who reported the vulnerabilities. Its `orjson` extra
provides the `orjson` module, so LangChain and `jupyter_client` need no changes.
See their
[write-up](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson).

`exclude-dependencies` under `[tool.uv]` keeps orjson out of the lock, and the
default `orjson-fork` dependency group adds the fork. Both apply to this repo
only. People who install `referia[llm]` with pip still get orjson.

To undo it, remove both settings and the group, then run `uv lock`.

Setting `Session.packer` and `Session.unpacker` to `json` in the local Jupyter
configuration keeps orjson out of kernel messages.

## Progress Updates

### 2026-12-28

Task created and orjson held at 3.11.9.

### 2027-01-01

Replaced orjson 3.11.9 with `meteorjson` 3.13.0.
