"""Brownian coverage walk for MPPCA lens components (CIP-000C).

The implementation lives in vongole (``vongole.functions.grain.ppca_walk``). This
module re-exports it so ``referia.assess.compute.ppca_walk`` imports work.
Pages resolve ``ppca_coverage_walk`` from vongole's admitted registry.
"""

from __future__ import annotations

from vongole.functions.grain.ppca_walk import (
    PPCA_WALK_FIELDS,
    ppca_coverage_walk,
    ppca_coverage_walk_spec,
)

__all__ = ["PPCA_WALK_FIELDS", "ppca_coverage_walk", "ppca_coverage_walk_spec"]
