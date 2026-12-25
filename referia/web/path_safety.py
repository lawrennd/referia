"""Filesystem path helpers that keep URL segments inside a configured root.

The web layer treats every URL path as untrusted input (CIP-000E). Authentication,
if added later, identifies who may use the server; it does not make ``../``
safe. Callers in ``referia.web.routes`` must use these helpers before any
``Path`` operation or ``os.chdir`` that depends on a request path.

``WebReviewer`` receives only directories that the routes layer has already
validated.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path


class PathOutsideRootError(ValueError):
    """Raised when a URL path would resolve outside the configured root."""


def safe_path_under_root(
    root: Path | str,
    url_path: str = "",
    *,
    link_roots: Sequence[Path | str] = (),
) -> Path:
    """Resolve *url_path* under *root*, rejecting traversal.

    Empty *url_path* (after stripping slashes) returns the resolved root.
    Leading slashes are stripped so HTTP paths such as ``/etc/passwd`` are
    treated as *root*/``etc/passwd``, not the OS absolute path.

    A path that resolves outside *root* is normally rejected, links included.
    *link_roots* names folders that a link inside *root* may lead to (CIP-002F:
    a variant folder's stage configs are links into the primary study).  Such
    a path comes back as it is spelled under *root*, not resolved, so the
    caller works in the folder it served rather than in the link's target.

    Raises:
        PathOutsideRootError: if any segment is ``..``, a segment is an absolute
            path, or the resolved path is not inside *root* (including via
            symlinks) or one of *link_roots*.
    """
    root_p = Path(root).resolve()
    clean = (url_path or "").strip("/")
    if not clean:
        return root_p

    parts: list[str] = []
    for part in Path(clean).parts:
        if part in (".", ""):
            continue
        if part == ".." or Path(part).is_absolute():
            raise PathOutsideRootError("Path outside root rejected")
        parts.append(part)

    lexical = root_p.joinpath(*parts)
    candidate = lexical.resolve()
    try:
        candidate.relative_to(root_p)
    except ValueError as exc:
        if any(is_path_under_root(candidate, link_root) for link_root in link_roots):
            return lexical
        raise PathOutsideRootError("Path outside root rejected") from exc
    return candidate


def is_path_under_root(path: Path | str, root: Path | str) -> bool:
    """Return True if *path* resolves inside *root* (symlink-aware)."""
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


def is_path_under_any_root(path: Path | str, roots: list[Path | str]) -> bool:
    """Return True if *path* resolves inside any of *roots*."""
    return any(is_path_under_root(path, root) for root in roots)
