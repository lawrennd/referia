---
id: "2026-12-24_cip0031-runbutton-stop"
title: "RunButton: Stop after batch and Stop now buttons"
category: "features"
status: "In Progress"
priority: "Medium"
created: "2026-12-24"
last_updated: "2026-12-25"
owner: "Neil Lawrence"
github_issue: ""
dependencies:
  - "2026-12-24_cip0031-stop-after-batch"
  - "2026-12-24_cip0031-stop-now"
related_cips:
  - "0031"
---

# Task: RunButton stop buttons and routes

## Description

While a run is not in a terminal state, the status panel (`_status_html` in
`referia/web/run_routes.py`) shows **Stop after batch** and **Stop now**
(CIP-0031, "RunButton"). Both post to `POST /run-pipeline/{name}/stop` with
`mode=after_batch` or `mode=now`; Stop now sits behind an `hx-confirm` saying
the current batch will be lost.

Once a stop after batch is pending, the panel shows "Stopping after this
batch…" and only the Stop now button.

## Acceptance Criteria

- [x] Both modes return the status panel, so polling continues until the run ends.
- [x] An unknown `run_id` is refused (`_known_run_id`).
- [x] The route uses the stored `Popen` handle from `_processes(request)` when it has one.
- [x] The pending message appears after a stop after batch.
- [x] Root variants with `config_path` exist, like the plan, start and status routes.
- [ ] The RunButton docs describe both stops.

## Related

- CIP: 0031 (Implementation Plan steps 4 and 6)

## Progress Updates

### 2026-12-24

Task created with Ready status when CIP-0031 was accepted.

### 2026-12-25

In Progress. Routes, buttons, pending message and root variants done and tested. Outstanding: RunButton docs (no page exists yet; deferred to CIP compression).
