"""Detect external edits to review stores and merge them into a Save.

``referia serve`` keeps a review's data in memory between requests.  If the
output file is edited elsewhere (a text editor, a script, another reviewer)
a plain Save would write the in-memory frame back and silently revert those
edits.  The helpers here let :class:`~referia.assess.web_review.WebReviewer`
record what each store file looked like when it was loaded, work out which
cells the reviewer actually changed since then, and re-apply only those
cells on top of a fresh load of the changed files.
"""

import hashlib
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd

MISSING = object()
"""Sentinel for a cell or key that is absent from a frame."""

Stamp = Optional[Tuple[int, int, Optional[str]]]


def file_stamp(path: Path) -> Stamp:
    """Return ``(mtime_ns, size, sha256)`` for *path*, or ``None`` if absent.

    The hash is ``None`` for paths that cannot be read as a file (for
    example a directory store); those are compared on mtime and size only.
    """
    try:
        st = path.stat()
    except OSError:
        return None
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        digest = None
    return (st.st_mtime_ns, st.st_size, digest)


def stamp_changed(path: Path, stamp: Stamp) -> bool:
    """Return True when *path* no longer matches *stamp*.

    A matching mtime and size is taken as unchanged without hashing; when
    they differ the content hash decides, so a touch or a rewrite with
    identical bytes is not reported as a change.
    """
    try:
        st = path.stat()
    except OSError:
        return stamp is not None
    if stamp is None:
        return True
    if (st.st_mtime_ns, st.st_size) == tuple(stamp[:2]):
        return False
    current = file_stamp(path)
    if current is None:
        return True
    if current[2] is not None and current[2] == stamp[2]:
        return False
    return True


def _is_na(value: Any) -> bool:
    if value is MISSING or value is None:
        return True
    return pd.api.types.is_scalar(value) and bool(pd.isna(value))


def cells_equal(a: Any, b: Any) -> bool:
    """Compare two cell values, treating all missing markers as equal."""
    if a is b:
        return True
    a_na, b_na = _is_na(a), _is_na(b)
    if a_na or b_na:
        return a_na and b_na
    try:
        eq = a == b
    except Exception:
        return False
    if isinstance(eq, (bool, np.bool_)):
        return bool(eq)
    try:
        return bool(np.all(eq)) and np.shape(a) == np.shape(b)
    except Exception:
        return False


def lookup(frame: Any, index: Any, column: Any = MISSING) -> Any:
    """Return ``frame[index, column]`` (or ``frame[index]`` for a Series), else MISSING."""
    if frame is None:
        return MISSING
    if isinstance(frame, pd.Series):
        return frame[index] if index in frame.index else MISSING
    if column not in frame.columns or index not in frame.index:
        return MISSING
    return frame.at[index, column]


def changed_keys(now: pd.Series, old: Optional[pd.Series]) -> List[Any]:
    """Keys of a singleton (parameters) store whose value differs from *old*."""
    return [key for key, value in now.items() if not cells_equal(value, lookup(old, key))]


def changed_cells(now: pd.DataFrame, old: Optional[pd.DataFrame]) -> Iterator[Tuple[Any, Any]]:
    """Yield ``(index, column)`` for every cell of *now* that differs from *old*.

    Both frames must have unique indexes.  Cells that are missing in *old*
    count as changed only when *now* holds a value.
    """
    for column in now.columns:
        for index, value in now[column].items():
            if not cells_equal(value, lookup(old, index, column)):
                yield index, column


def partition_changed(now: Any, old: Any) -> bool:
    """Return True when a whole partition differs from its snapshot."""
    if old is None:
        return not now.empty
    if type(now) is not type(old) or now.shape != old.shape:
        return True
    if not now.index.equals(old.index):
        return True
    if isinstance(now, pd.DataFrame) and not now.columns.equals(old.columns):
        return True
    if now.equals(old):
        return False
    now_values = np.asarray(now, dtype=object).ravel()
    old_values = np.asarray(old, dtype=object).ravel()
    return any(not cells_equal(a, b) for a, b in zip(now_values, old_values))


def store_paths(interface: Any, types: List[str], base: Path) -> Dict[str, List[Path]]:
    """Map each flow type in *types* to the store files the interface names.

    Handles single-file stores (``filename`` plus optional ``directory``)
    and stacked inputs that list ``specifications``.  Relative paths are
    resolved against *base*, the review directory.
    """
    def collect(details: Any, out: List[Path]) -> None:
        if not isinstance(details, dict):
            return
        filename = details.get("filename")
        if isinstance(filename, str) and filename:
            path = Path(str(details.get("directory", "."))).expanduser() / filename
            root = Path(str(details.get("base_directory") or base)).expanduser()
            out.append(path if path.is_absolute() else root / path)
        for spec in details.get("specifications") or []:
            collect(spec, out)

    paths: Dict[str, List[Path]] = {}
    for typ in types:
        try:
            if typ not in interface:
                continue
            details = interface[typ]
        except (KeyError, TypeError, ValueError):
            continue
        found: List[Path] = []
        collect(details, found)
        if found:
            paths[typ] = found
    return paths
