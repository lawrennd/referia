"""CIP-0029 / CIP-0028: referia inherits lynguine; vongole by composition."""

from __future__ import annotations

import pytest
import lynguine.assess.compute

from referia.assess.compute import (
    Compute,
    _BOUND_METHOD_REGISTRY_EXCEPTIONS,
    _VONGOLE_RELOCATED_SEEDS,
)
from referia.assess.data import CustomDataFrame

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

# Still Python-only on the composed surface (not vongole-admitted).
_STILL_PYTHON_ONLY = frozenset(
    {
        "run_analysis_multiverse",
        "subject_grain_ensure_seed_names",
        "stamp_dialogue_doc_ids",
        "audit_unit_anonymisation",
        "document_soft_topic_distributions",
        "emd_distance_matrix",
        "fromisoformat",
        "strptime",
    }
)

# CIP-0006 Wave 2 B — must resolve via vongole.
_WAVE2_B_RELOCATED = frozenset(
    {
        "llm_extract_phrases",
        "segment_dialogue_units",
    }
)

# Admitted by vongole CIP-0010 — must resolve via vongole.
_VONGOLE_CIP0010_ADMITTED = frozenset(
    {
        "run_stories_follow_stories",
        "subject_grain_name_focus_topic",
    }
)


def test_compute_inherits_lynguine_not_vongole_shim():
    assert issubclass(Compute, lynguine.assess.compute.Compute)
    compute = Compute({"input": {}})
    assert isinstance(compute, lynguine.assess.compute.Compute)
    assert compute.compute_profile == "restricted"
    assert getattr(compute, "_compose_registry", False) is True
    try:
        import vongole.assess.compute as vc

        assert not issubclass(Compute, vc.Compute)
    except ImportError:
        pass


def test_interface_can_override_to_unrestricted():
    compute = Compute({"input": {}, "compute_profile": "unrestricted"})
    assert compute.compute_profile == "unrestricted"


def test_compute_from_flow_accepts_di_kwargs():
    engine = CustomDataFrame.compute_from_flow(
        {"input": {}}, compute_profile="restricted"
    )
    assert isinstance(engine, Compute)
    assert engine.compute_profile == "restricted"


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


def test_cip0006_wave2_relocated_on_restricted_surface():
    compute = Compute({"input": {}})
    entries = {
        e["name"]: e for e in compute._compute_functions_list()
    }
    for name in _WAVE2_B_RELOCATED:
        assert name in entries, f"missing Wave 2 admission {name!r}"
        doc = (entries[name].get("docstr") or "").lower()
        assert "vongole" in doc, f"{name!r} should be vongole-admitted"
    assert not (_WAVE2_B_RELOCATED & _BOUND_METHOD_REGISTRY_EXCEPTIONS)
    assert not (_WAVE2_B_RELOCATED & _STILL_PYTHON_ONLY)


def test_vongole_cip0010_functions_come_from_vongole():
    compute = Compute({"input": {}})
    entries = compute._compute_functions_list()
    for name in _VONGOLE_CIP0010_ADMITTED:
        found = [e for e in entries if e["name"] == name]
        assert len(found) == 1, f"expected one entry for {name!r}, got {len(found)}"
        doc = (found[0].get("docstr") or "").lower()
        assert "vongole" in doc, f"{name!r} should be vongole-admitted"
    assert not (_VONGOLE_CIP0010_ADMITTED & _BOUND_METHOD_REGISTRY_EXCEPTIONS)
    assert not (_VONGOLE_CIP0010_ADMITTED & _STILL_PYTHON_ONLY)


def test_liquid_yaml_name_retired():
    """Access collapse: no referia liquid entry with data=self."""
    compute = Compute({"input": {}})
    names = {e["name"] for e in compute._compute_functions_list()}
    assert "liquid" not in names
    assert "liquid" not in _BOUND_METHOD_REGISTRY_EXCEPTIONS
    assert "render_liquid" in names  # lynguine access surface


def test_sole_restricted_no_bound_methods_or_python_only_leaks():
    """CIP-0028 / CIP-0029: parent-only YAML; no Compute-bound rows."""
    assert _BOUND_METHOD_REGISTRY_EXCEPTIONS == frozenset()
    compute = Compute({"input": {}})
    assert compute.compute_profile == "restricted"
    names = {e["name"] for e in compute._compute_functions_list()}
    for name in _STILL_PYTHON_ONLY:
        assert name not in names, f"Python-only name still YAML-registered: {name!r}"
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
