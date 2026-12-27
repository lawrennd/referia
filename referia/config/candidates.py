"""Where a study keeps its local candidate compute functions (CIP-002A)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

DEFAULT_CANDIDATE_DIRNAME = "_compute"


def resolve_candidate_paths(
    compute_profile: str | None,
    candidate_paths: Sequence[str | Path] | None,
    project_root: str | Path,
) -> list[str] | None:
    """Return the candidate paths to load, or ``None`` when there are none.

    Explicit *candidate_paths* are used as given. Otherwise, under the
    ``development`` profile only, a ``_compute`` folder in *project_root* is the
    default. It is returned as a relative path, which
    ``vongole.candidates.load_candidate_paths`` resolves against the project
    root and checks for confinement like any other candidate path.
    """
    if candidate_paths:
        return [str(p) for p in candidate_paths]
    if (
        compute_profile == "development"
        and (Path(project_root) / DEFAULT_CANDIDATE_DIRNAME).is_dir()
    ):
        return [DEFAULT_CANDIDATE_DIRNAME]
    return None
