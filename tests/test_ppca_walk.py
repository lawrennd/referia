"""Siding: Brownian coverage walk for MPPCA lens components."""

import json

import numpy as np
import pytest

from referia.assess.compute.ppca_walk import ppca_coverage_walk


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


def test_walk_shapes_and_coverage_md():
    X, R = _planted()
    spec_json, md, mean_cov = ppca_coverage_walk(
        X, R, sigma2=0.04, vq_walk_frames=6, vq_walk_subspace=4
    )
    spec = json.loads(spec_json)
    assert len(spec["frames"]) == 6
    assert len(spec["data"][0]["x"]) == 60
    assert len(spec["data"][1]["x"]) == 3
    assert 0.0 <= mean_cov <= 1.0
    assert "lens 2" in md and "95%" in md


def test_tight_components_cover_well():
    X, R = _planted()
    _, _, mean_cov = ppca_coverage_walk(
        X, R, sigma2=0.04, vq_walk_frames=8, vq_walk_subspace=6
    )
    assert mean_cov > 0.7


def test_mismatched_R_raises():
    X, _ = _planted()
    with pytest.raises(ValueError, match="must be"):
        ppca_coverage_walk(X, np.ones((5, 2)))
