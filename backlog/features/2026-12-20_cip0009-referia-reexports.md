
### 2026-12-20 (implemented)

Branch `cip0009-vq-reexports`. `referia.assess.compute.vq` now re-exports `subject_vq_fit`, `vq_walk_figure`, `expand_vq_responsibilities` (and the field tuples) from `vongole.functions.grain.vq`. `referia.util.plotly_figures` keeps the names `vq_projection_walk_plotly_spec` and `stiefel_step_scale` as re-exports of `vongole.functions.grain.figures`. About 700 lines of duplicate code and the `_as_*` helpers were removed; `local_uq` helpers (`_ellipse_polyline`, `_UQ_PALETTE`) are kept as other builders still use them. `pyproject.toml` requires `vongole>=0.1.0a11`; `uv.lock` pins the `0.1.0a11` merge commit.

Tests: tests that exercised the removed skip-if-stored path, the `_as_*` coercers and the walk-builder edge cases moved to vongole (`test_cip0009_vq_walk.py`). `test_compute_vq.py` now checks geometry-only fit, the figure via `vq_walk_figure`, blank-knob fallback through the admitted entry, empty-store blank spec, and that the names are the vongole objects. Full suite: 1299 passed, 1 skipped, 19 xfailed, 3 xpassed.

Behaviour change to note for pages: `subject_vq_fit` no longer skips on stored `cluster_ids`/`vq_spec` (CIP-001F memoisation replaces it), and no longer takes `vq_walk_*` knobs. The study pages move those to `vq_walk_figure` in the next task.
