"""CIP-0007 Phase 4a / CIP-0028 Waves 1–3: referia inherits vongole; sole restricted."""

from __future__ import annotations

import pytest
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

# CIP-0028 Wave 3 — former parallel referia YAML names (Python APIs remain).
_WAVE3_LOCAL_YAML_DROPPED = frozenset(
    {
        "llm_extract_phrases",
        "llm_extract",
        "llm_embed",
        "llm_embed_extraction_phrases",
        "segment_dialogue_units",
        "stamp_dialogue_doc_ids",
        "audit_unit_anonymisation",
        "subject_grain_confirm_split",
        "subject_grain_undo_split",
        "subject_grain_seed_fit",
        "subject_grain_reset",
        "subject_grain_fit",
        "document_soft_topic_distributions",
        "emd_distance_matrix",
        "identity",
        "fromisoformat",
        "strptime",
    }
)


def test_compute_inherits_vongole():
    assert issubclass(Compute, vongole.assess.compute.Compute)
    compute = Compute({"input": {}})
    assert isinstance(compute, vongole.assess.compute.Compute)
    assert compute.compute_profile == "restricted"


def test_interface_can_override_to_unrestricted():
    compute = Compute({"input": {}, "compute_profile": "unrestricted"})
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


def test_wave3_sole_restricted_no_parallel_yaml():
    """Wave 3 / REQ-001B: no local YAML rows; empty exceptions; parent-only."""
    assert _BOUND_METHOD_REGISTRY_EXCEPTIONS == frozenset()
    compute = Compute({"input": {}})
    assert compute.compute_profile == "restricted"
    names = {e["name"] for e in compute._compute_functions_list()}
    for name in _WAVE3_LOCAL_YAML_DROPPED:
        assert name not in names, f"Wave 3 local YAML name still registered: {name!r}"
    # No Compute-bound methods / data=self rows on the YAML surface
    for entry in compute._compute_functions_list():
        fn = entry.get("function")
        assert not (
            getattr(fn, "__self__", None) is compute
        ), f"bound Compute method still YAML-registered: {entry.get('name')!r}"
        defaults = entry.get("default_args") or {}
        assert defaults.get("data") is not compute, (
            f"data=self still on YAML entry: {entry.get('name')!r}"
        )


def test_wave3_unknown_yaml_name_fails_closed():
    compute = Compute({"input": {}})
    with pytest.raises(ValueError, match="restricted") as excinfo:
        compute.gcf_("no_such_referia_local_fn", None)
    msg = str(excinfo.value)
    assert "lynguine access" in msg or "vongole-admitted" in msg
