"""Vector quantisation of phrase embeddings (CIP-001A, CIP-0009).

The implementation lives in vongole (``vongole.functions.grain.vq``): the
codebook fit ``subject_vq_fit``, the projection-walk figure ``vq_walk_figure``
and the QR lift ``expand_vq_responsibilities``. This module re-exports them so
existing ``referia.assess.compute.vq`` imports keep working.
"""

from __future__ import annotations

from vongole.functions.grain.vq import (
    VQ_FIT_FIELDS,
    VQ_WALK_FIELDS,
    expand_vq_responsibilities,
    subject_vq_fit,
    vq_walk_figure,
)

__all__ = [
    "VQ_FIT_FIELDS",
    "VQ_WALK_FIELDS",
    "expand_vq_responsibilities",
    "subject_vq_fit",
    "vq_walk_figure",
]
