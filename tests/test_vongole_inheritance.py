"""CIP-0007 Phase 4a: referia inherits vongole; relocated seeds not duplicated."""

from __future__ import annotations

import vongole.assess.compute

from referia.assess.compute import (
    Compute,
    _BOUND_METHOD_REGISTRY_EXCEPTIONS,
    _VONGOLE_RELOCATED_SEEDS,
)


def test_compute_inherits_vongole():
    assert issubclass(Compute, vongole.assess.compute.Compute)
    compute = Compute({"input": {}})
    assert isinstance(compute, vongole.assess.compute.Compute)
    assert compute.compute_profile == "unrestricted"


def test_relocated_seeds_come_from_vongole_not_local_duplicate():
    compute = Compute({"input": {}})
    entries = compute._compute_functions_list()
    by_name: dict[str, list] = {}
    for entry in entries:
        by_name.setdefault(entry["name"], []).append(entry)

    for name in _VONGOLE_RELOCATED_SEEDS:
        assert name in by_name, f"missing relocated seed {name!r}"
        assert len(by_name[name]) == 1, f"duplicate registry entries for {name!r}"
        doc = (by_name[name][0].get("docstr") or "").lower()
        assert "vongole" in doc, f"{name!r} should be vongole-admitted"


def test_bound_method_exceptions_are_listed():
    """Intermediate (1): bound methods allowed only when listed with removal date."""
    compute = Compute({"input": {}})
    local_names = {
        e["name"]
        for e in compute._compute_functions_list()
        if e["name"] not in _VONGOLE_RELOCATED_SEEDS
        and "vongole-admitted" not in (e.get("docstr") or "")
    }
    # Spot-check known bound wrappers appear in the exception set.
    for name in (
        "liquid",
        "run_analysis_multiverse",
        "named_store_status",
        "subject_grain_propose_split",
    ):
        assert name in _BOUND_METHOD_REGISTRY_EXCEPTIONS
        assert name in local_names or name == "liquid"
