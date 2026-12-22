"""CIP-000C: the MPPCA coverage walk is a vongole component re-exported by referia."""

import json

import numpy as np
import pytest

from referia.assess.compute.ppca_walk import PPCA_WALK_FIELDS, ppca_coverage_walk


def _planted(n_per=20, d=16, k=3, seed=0):
    rng = np.random.default_rng(seed)
    X, R = [], []
    for j in range(k):
        mu = rng.normal(size=d) * 2.0
        X.append(mu + 0.2 * rng.normal(size=(n_per, d)))
        r = np.zeros((n_per, k))
        r[:, j] = 1.0
        R.append(r)
    return np.vstack(X), np.vstack(R)


def test_ppca_walk_is_vongole_reexport():
    import vongole.functions.grain.ppca_walk as vpw

    assert ppca_coverage_walk is vpw.ppca_coverage_walk


def test_walk_outputs_named_and_valid():
    X, R = _planted()
    out = ppca_coverage_walk(X, R, sigma2=0.04, vq_walk_frames=6, vq_walk_subspace=4)
    assert set(out) == set(PPCA_WALK_FIELDS)
    spec = json.loads(out["ppca_walk_spec"])
    assert len(spec["frames"]) == 6
    assert 0.0 <= out["ppca_coverage_mean"] <= 1.0
    assert "lens 2" in out["ppca_coverage_md"]


def test_mismatched_R_raises():
    X, _ = _planted()
    with pytest.raises(ValueError):
        ppca_coverage_walk(X, np.ones((5, 2)))


def test_admitted_and_resolvable_by_name():
    from vongole.registry import admitted_compute_entries
    from vongole.seeds import load_seeds

    load_seeds()
    names = {e["name"] for e in admitted_compute_entries(minimum_level="L1")}
    assert "ppca_coverage_walk" in names
