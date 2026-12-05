"""CIP-0007 Phase 4a / CIP-0028 Wave 1–2: referia inherits vongole; no local duplicates."""

from __future__ import annotations

import vongole.assess.compute

from referia.assess.compute import (
    Compute,
    _BOUND_METHOD_REGISTRY_EXCEPTIONS,
    _VONGOLE_RELOCATED_SEEDS,
)

# CIP-0028 Wave 1–2 B — must resolve via vongole, not local wrappers.
_WAVE_B_RELOCATED = frozenset(
    {
        "named_store_status",
        "run_wordlist_floor",
        "run_question_type_stress",
        "pipeline_dag_figure",
        "pipeline_stage_params_md",
        "run_document_distance_analysis",
        "run_format_share_compare",
        "run_basis_share_compare",
    }
)

# CIP-0028 Wave 2 bucket C — dropped from YAML registry (Python helpers remain).
_WAVE2_C_DROPPED = frozenset(
    {
        "llm_classify_grounds",
        "run_rebuild_speaker_turns",
        "run_stories_follow_stories",
        "run_analysis_multiverse",
        "run_kind_reconstruction",
        "run_basis_reconstruction",
        "run_lens_reconstruction",
        "subject_grain_propose_split",
        "subject_grain_name_focus_topic",
        "subject_grain_ensure_seed_names",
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


def test_wave_b_relocated_not_in_bound_exceptions():
    assert _WAVE_B_RELOCATED <= _VONGOLE_RELOCATED_SEEDS
    assert not (_WAVE_B_RELOCATED & _BOUND_METHOD_REGISTRY_EXCEPTIONS)


def test_liquid_yaml_name_retired():
    """Access collapse: no referia liquid entry with data=self."""
    compute = Compute({"input": {}})
    names = {e["name"] for e in compute._compute_functions_list()}
    assert "liquid" not in names
    assert "liquid" not in _BOUND_METHOD_REGISTRY_EXCEPTIONS
    assert "render_liquid" in names  # lynguine access surface


def test_wave2_bound_exceptions_empty_and_c_dropped():
    """Wave 2: frozenset empty; bucket C absent from YAML registry."""
    assert _BOUND_METHOD_REGISTRY_EXCEPTIONS == frozenset()
    compute = Compute({"input": {}})
    names = {e["name"] for e in compute._compute_functions_list()}
    for name in _WAVE2_C_DROPPED:
        assert name not in names, f"Wave 2 C name still YAML-registered: {name!r}"
