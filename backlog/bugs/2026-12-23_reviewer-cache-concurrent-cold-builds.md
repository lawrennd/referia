---
id: "2026-12-23_reviewer-cache-concurrent-cold-builds"
title: "Concurrent cold reviewer builds slow page reloads by 20x"
status: "Completed"
priority: "High"
created: "2026-12-23"
last_updated: "2026-12-23"
category: "bugs"
related_cips: []
owner: "Neil Lawrence"
dependencies: []
tags:
- web
- performance
- reviewer-cache
---

# Task: Concurrent cold reviewer builds slow page reloads by 20x

## Description

The web server caches one `WebReviewer` per review page, keyed by the config
path and invalidated on mtime change. After a server restart every page is
cold, and a cold build (`WebReviewer.__init__` plus `from_flow`, dominated by
YAML `read_data`) is CPU-bound Python.

`_get_cached_reviewer` took no lock, so when several cold requests arrived at
once (for example reloading `/02_extract/` while `/02_embed/` was loading in
another tab) each request built its reviewer in parallel threads. The builds
shared the GIL and slowed each other superlinearly, and two requests for the
same page each built their own reviewer.

Measured on dods-pub-dialogue (in-process `TestClient`):

| Case | Before | After |
|---|---|---|
| Cold `02_extract`, alone | 4.5 s | 4.5 s |
| Cold `02_embed`, alone | 19.3 s | 19.3 s |
| `02_embed` + `02_extract` ×2, concurrent | 103 s / 121 s | 15.6 s / 7.2 s |
| Warm load | 0.6 s | 0.6 s |

## Acceptance Criteria

- [x] Two concurrent cold requests for the same page build the reviewer once.
- [x] Cold builds of different pages never run at the same time.
- [x] Cache hits return without waiting for an in-progress build.
- [x] A failed build is not cached and still returns 503 with a load error.

## Implementation Notes

`referia/web/routes.py`: a module-level `_REVIEWER_BUILD_LOCK` serialises
cold builds, with a double-checked cache lookup so a request queued behind a
build of the same page reuses the result. The lock is module-level rather
than on `app_state` because tests pass a `MagicMock` as the app state. The
build itself moved into `_build_reviewer`.

Serialising cold builds does not reduce the cost of a single build. Reducing
the YAML parse time (C loader, or a columnar store) would be a separate task.

## Related

- Code: `referia/web/routes.py` (`_get_cached_reviewer`, `_build_reviewer`)
- Tests: `tests/test_web_app.py::TestGetCachedReviewer`

## Progress Updates

### 2026-12-23
Diagnosed a slow `/02_extract/` reload after a server restart as overlapping
cold builds. Added the build lock and tests; status Completed.
