"""Find, build and cache the ``WebReviewer`` that serves a request.

In single-config mode there is one reviewer, in ``app.state.reviewer``. In
root-server mode a URL path names a config under the root, and its reviewer is
loaded on first use and kept in ``app.state.reviewer_cache``.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

from fastapi import Request

from referia.assess.runner import read_run_marker_token
from referia.config.files import config_in_directory, is_explicit_config_path
from referia.util import dates
from referia.web.path_safety import PathOutsideRootError, safe_path_under_root
from referia.web.responses import _load_failure_detail

log = logging.getLogger(__name__)


def _candidate_study_roots(
    app_state: Any,
    config_file: Path | None = None,
    reviewer: Any = None,
) -> list[Path]:
    """Return real filesystem directories that may hold ``.referia-run/``."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(raw: Any) -> None:
        if not isinstance(raw, (str, os.PathLike)):
            return
        text = str(raw).strip()
        if not text:
            return
        try:
            resolved = Path(text).expanduser().resolve()
        except OSError:
            return
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)

    _add(getattr(app_state, "root", None))
    _add(getattr(app_state, "directory", None))
    if isinstance(config_file, Path):
        _add(config_file.parent)
    if reviewer is not None:
        _add(getattr(reviewer, "_directory", None))
    return roots


def _current_run_marker(
    app_state: Any,
    config_file: Path | None = None,
    reviewer: Any = None,
) -> tuple[Path | None, tuple[int, int] | None]:
    """Return ``(study_root, marker_token)`` when a run marker exists on disk."""
    for root in _candidate_study_roots(app_state, config_file, reviewer):
        token = read_run_marker_token(root)
        if token is not None:
            return root, token
    return None, None


def _reviewer_config_file(reviewer: Any) -> Path | None:
    """Resolve *reviewer*'s config file path when backed by a real directory."""
    directory = getattr(reviewer, "_directory", None)
    iface = getattr(reviewer, "_interface", None)
    user_file = getattr(iface, "user_file", None) if iface is not None else None
    if isinstance(directory, (str, os.PathLike)) and isinstance(user_file, str) and user_file:
        try:
            return (Path(directory) / user_file).expanduser().resolve()
        except OSError:
            return None
    return None


def _reviewer(request: Request, *, refresh_stale: bool = False):
    reviewer = request.app.state.reviewer
    if reviewer is not None:
        _root, marker = _current_run_marker(request.app.state, reviewer=reviewer)
        if marker is not None and getattr(reviewer, "_loaded_run_marker", None) != marker:
            try:
                reviewer.load_flows(reload=True)
                reviewer._loaded_run_marker = marker
            except Exception:
                log.exception("Failed to reload single-config reviewer after run marker update")
        if refresh_stale:
            _refresh_stale_reviewer(reviewer)
        return reviewer
    # Root-server: unprefixed routes (``/record``, ``/save``, …) serve the
    # hub — permalink ``/`` in CIP-0022 mode, else ``{root}/_referia.md``
    # or ``{root}/_referia.yml`` (CIP-0010).
    root = getattr(request.app.state, "root", None)
    if root is not None:
        tree = getattr(request.app.state, "permalink_tree", None)
        if tree is not None:
            from referia.config.permalinks import lookup_permalink

            if lookup_permalink(tree, "/") is not None:
                return _root_reviewer(request, "", refresh_stale=refresh_stale)
        elif config_in_directory(root) is not None:
            return _root_reviewer(request, "", refresh_stale=refresh_stale)
    from fastapi import HTTPException
    raise HTTPException(
        status_code=503,
        detail=(
            "Review session could not be initialised. "
            "Check the server log for startup errors — likely a missing or "
            "malformed config, or a data file that could not be loaded."
        ),
    )


def _refresh_stale_reviewer(reviewer: Any) -> None:
    """Reload *reviewer* on a new day or if its store files changed (no unsaved edits)."""
    refresh = getattr(reviewer, "refresh_if_stale", None)
    if not callable(refresh):
        return
    try:
        refresh()
    except Exception:
        log.exception("Failed to reload reviewer for a new day, or after its data files changed on disk")


def _variant_link_roots(root: Path) -> list[Path]:
    """The primary study a variant folder's config links may lead to (CIP-002F).

    Empty for any folder that is not a variant, so the jail is unchanged there.
    """
    from referia.assess.variants import VariantError, read_variant_manifest

    try:
        manifest = read_variant_manifest(root)
    except (VariantError, OSError, ValueError):
        return []
    if manifest is None:
        return []
    return [Path(manifest["primary_root"]).expanduser().resolve()]


def _resolve_config_path(root: str, url_path: str) -> tuple[Path, str]:
    """Map a URL path to ``(config_file, user_file)`` under *root*.

    Handles:
    - ``"theses/examined/introduction"``              → …/introduction/_referia.md or ``_referia.yml``
    - ``"theses/examined/introduction/"``              → same (trailing slash stripped)
    - ``"theses/examined/introduction/_referia_v2.yml"`` → explicit yml/md file

    A directory prefers ``_referia.md`` when both files exist.

    Raises ``HTTPException`` 400 for path traversal, 404 if the config is missing.
    """
    from fastapi import HTTPException

    root_p = Path(root).resolve()
    clean = url_path.strip("/")

    try:
        if clean and is_explicit_config_path(clean):
            candidate = safe_path_under_root(
                root_p, clean, link_roots=_variant_link_roots(root_p)
            )
            user_file = candidate.name
        elif clean:
            config_dir = safe_path_under_root(root_p, clean)
            found = config_in_directory(config_dir)
            if found is None:
                raise HTTPException(status_code=404, detail="Config not found")
            candidate = found
            user_file = found.name
        else:
            found = config_in_directory(root_p)
            if found is None:
                raise HTTPException(status_code=404, detail="Config not found")
            candidate = found
            user_file = found.name
    except PathOutsideRootError:
        raise HTTPException(status_code=400, detail="Path outside root rejected")

    if not candidate.exists():
        raise HTTPException(status_code=404, detail="Config not found")

    return candidate, user_file


_REVIEWER_BUILD_LOCK = threading.Lock()


def _get_cached_reviewer(
    app_state, config_file: Path, user_file: str, *, refresh_stale: bool = False
):
    """Return the ``WebReviewer`` for *config_file*, loading or refreshing from cache.

    Cache entries are keyed by absolute config file path and invalidated when
    the file's ``mtime`` changes, so editing a ``_referia.yml`` on disk takes
    effect on the next request without restarting the server.  When
    *refresh_stale* is True (page and record-panel GETs), a cached reviewer
    also reloads its data files if they changed on disk and nothing is unsaved;
    mutation routes leave ``refresh_stale=False`` so external changes made
    while the page was open are merged (and conflict-checked) on Save.

    Cold builds run one at a time under ``_REVIEWER_BUILD_LOCK``; cache hits
    do not take the lock.
    """
    from fastapi import HTTPException

    key = str(config_file)
    try:
        mtime = config_file.stat().st_mtime
    except OSError as exc:
        log.exception("Config not accessible: %s", config_file)
        raise HTTPException(status_code=404, detail="Config not accessible") from exc

    _root, marker = _current_run_marker(app_state, config_file=config_file)
    cache_stamp: Any = mtime if marker is None else (mtime, marker)

    cached = app_state.reviewer_cache.get(key)
    if cached is not None and cached[0] == cache_stamp:
        if refresh_stale:
            _refresh_stale_reviewer(cached[1])
        return cached[1]

    # Builds are CPU-bound Python, so concurrent builds share the GIL and slow
    # each other superlinearly; serialise them, and re-check the cache after
    # waiting so a request queued behind a build of the same page reuses it.
    with _REVIEWER_BUILD_LOCK:
        cached = app_state.reviewer_cache.get(key)
        if cached is None or cached[0] != cache_stamp:
            rev = _build_reviewer(app_state, config_file, user_file)
            if marker is not None:
                rev._loaded_run_marker = marker
            app_state.reviewer_cache[key] = (cache_stamp, rev)
        return app_state.reviewer_cache[key][1]


def _build_reviewer(app_state, config_file: Path, user_file: str):
    """Construct a ``WebReviewer`` for *config_file*; 503 on load failure."""
    from fastapi import HTTPException
    from referia.assess.web_review import WebReviewer

    try:
        # Widen the CIP-000A jail to the serve root (sibling data under
        # --root, e.g. theses/criteria/) without unbounded_paths.
        extra_roots = []
        root = getattr(app_state, "root", None)
        if root:
            extra_roots.append(str(root))
        # CIP-002F: a variant folder is served with the study's folder named as
        # the project root, so candidate code resolves there.  Last, so it is
        # also the stop for site constants, as in the runner.
        project_root = getattr(app_state, "project_root", None)
        if project_root:
            extra_roots.append(str(project_root))
        return WebReviewer(
            user_file,
            str(config_file.parent),
            allowed_roots=extra_roots or None,
            compute_profile=getattr(app_state, "compute_profile", None),
            candidate_paths=getattr(app_state, "candidate_paths", None),
            project_root=(
                str(project_root)
                if project_root
                else str(root) if root else str(config_file.parent)
            ),
            run_date=dates.utc_today(),
        )
    except Exception as exc:
        log.exception("Failed to load config %s", config_file)
        # Record in the in-memory error registry (if it exists on app_state).
        # Do not store str(exc): the registry feeds /errors HTML (CIP-000E / CodeQL #21).
        load_errors = getattr(app_state, "load_errors", None)
        if load_errors is not None:
            import time as _time
            load_errors.append({
                "path": str(config_file),
                "type": type(exc).__name__,
                "time": _time.strftime("%Y-%m-%d %H:%M:%S"),
            })
        raise HTTPException(
            status_code=503, detail=_load_failure_detail(exc)
        ) from exc


def _resolve_root_config_file(request: Request, config_path: str) -> tuple[Path, str]:
    """Resolve ``(config_file, user_file)`` for a root-mode *config_path*."""
    tree = getattr(request.app.state, "permalink_tree", None)
    if tree is not None:
        from fastapi import HTTPException
        from referia.config.permalinks import lookup_permalink

        entry = lookup_permalink(tree, config_path or "/")
        if entry is None:
            raise HTTPException(status_code=404, detail="Config not found")
        return entry.path, entry.path.name
    return _resolve_config_path(request.app.state.root, config_path)


def _root_reviewer(request: Request, config_path: str, *, refresh_stale: bool = False):
    """Resolve and return the ``WebReviewer`` for a root-mode request."""
    config_file, user_file = _resolve_root_config_file(request, config_path)
    return _get_cached_reviewer(
        request.app.state, config_file, user_file, refresh_stale=refresh_stale
    )


def _config_path_prefix(config_path: str) -> str:
    """Normalise a URL config path to an absolute prefix string for JS injection.

    ``"theses/examined/introduction"`` → ``"/theses/examined/introduction"``
    """
    clean = config_path.strip("/")
    return f"/{clean}" if clean else ""
