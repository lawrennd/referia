"""CIP-0007 Phase 4a / CIP-0028 Wave 1: referia inherits vongole; no local duplicates."""

from __future__ import annotations

import vongole.assess.compute

from referia.assess.compute import (
    Compute,
    _BOUND_METHOD_REGISTRY_EXCEPTIONS,
    _VONGOLE_RELOCATED_SEEDS,
)

# CIP-0028 Wave 1 thin B — must resolve via vongole, not local wrappers.
_WAVE1_THIN_B = frozenset(
    {
        "named_store_status",
        "run_wordlist_floor",
        "run_question_type_stress",
        "pipeline_dag_figure",
        "pipeline_stage_params_md",
    }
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


def test_wave1_thin_b_not_in_bound_exceptions():
    assert _WAVE1_THIN_B <= _VONGOLE_RELOCATED_SEEDS
    assert not (_WAVE1_THIN_B & _BOUND_METHOD_REGISTRY_EXCEPTIONS)


def test_liquid_yaml_name_retired():
    """Access collapse: no referia liquid entry with data=self."""
    compute = Compute({"input": {}})
    names = {e["name"] for e in compute._compute_functions_list()}
    assert "liquid" not in names
    assert "liquid" not in _BOUND_METHOD_REGISTRY_EXCEPTIONS
    assert "render_liquid" in names  # lynguine access surface


def test_bound_method_exceptions_are_listed():
    """Intermediate (1): remaining bound methods listed until Wave 2/3."""
    compute = Compute({"input": {}})
    local_names = {
        e["name"]
        for e in compute._compute_functions_list()
        if e["name"] not in _VONGOLE_RELOCATED_SEEDS
        and "vongole-admitted" not in (e.get("docstr") or "")
    }
    for name in (
        "run_analysis_multiverse",
        "subject_grain_propose_split",
        "subject_grain_ensure_seed_names",
    ):
        assert name in _BOUND_METHOD_REGISTRY_EXCEPTIONS
        assert name in local_names
