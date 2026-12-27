---
id: "2026-12-27_default-candidate-path-compute"
title: "Look in _compute by default under the development compute profile"
status: "Completed"
priority: "Low"
category: "features"
created: "2026-12-27"
last_updated: "2026-12-27"
owner: "Neil Lawrence"
github_issue: ""
dependencies: []
related_cips:
  - "002A"
---

# Task: Look in `_compute` by default under the development compute profile

## Description

Studies keep their local `@candidate` functions in `_compute/`, but the folder
has to be named each time:

    referia serve --root . --compute-profile development --candidate-path _compute

With `--compute-profile development` and no `--candidate-path`, no local
functions are loaded and nothing says so. Make `_compute` under the project root
the default, so this is enough:

    referia serve --root . --compute-profile development

This applies to `referia serve` and `referia run`. The operator still has to
choose the development profile: a `_compute` folder must never be loaded just
because it exists.

## Acceptance Criteria

- [x] `referia serve --compute-profile development` loads `_compute/` when it exists, in both `--root` and `--directory` modes.
- [x] `referia run --compute-profile development` does the same, including for runs started from the web page.
- [x] `_compute` is looked up under the project root, not the current directory: `--project-root` if given, the primary study for `run --variant`, otherwise the served or run folder.
- [x] An explicit `--candidate-path` replaces the default rather than adding to it.
- [x] If there is no `_compute` folder, startup succeeds with no candidates, as now. An explicit path that is missing is still an error.
- [x] `_compute` is not loaded under `restricted`, `unrestricted` or no profile.
- [x] The default gets the same confinement check: a `_compute` that links outside the project root is refused.
- [x] `serve` prints the candidate path in use when it comes from the default.
- [x] The `--compute-profile` and `--candidate-path` help text describes the default.

## Implementation Notes

- Use one helper that takes the profile, the explicit paths and the project root,
  and returns the paths to load. Call it from `create_app` in
  `referia/web/app.py` (before both `load_candidate_paths` calls) and from
  `open_stage_reviewer` in `referia/assess/pipeline_run.py`, which already works
  out the primary study for a variant.
- Return the relative path `_compute`. `vongole.candidates.load_candidate_paths`
  resolves relative paths against the project root and checks confinement, so
  vongole needs no change.
- Store the result in `app.state.candidate_paths`, so the reviewers and
  `referia/web/run_routes.py` pick it up. `referia/cli.py` prints its own
  `candidate_paths` argument, so it should print the app state instead.
- Page YAML still may not set `candidate_paths` or the development profile.
- Extend `tests/test_cip002a_candidate_profile.py`, with a variant case alongside
  `tests/test_cip002f_serve_variants.py`.

## Related

- CIP: 002A (operator opt-in and candidate paths)
- Backlog: `2026-12-20_cip002a-development-candidate-profile`, `2026-12-24_cip002f-serve-variants`

## Progress Updates

### 2026-12-27

Task created with Proposed status.

### 2026-12-27

Implemented. `resolve_candidate_paths` in `referia/config/candidates.py` picks
the paths for `create_app` and `open_stage_reviewer`. The web Run button forwards
only explicit paths: its run can target a subfolder of the served root, so it
works out the default from its own root. Tests:
`tests/test_cip002a_default_candidate_path.py`.
