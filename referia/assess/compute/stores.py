"""Named-store status for the review pane (CIP-0017).

Wraps lynguine ``store_stat`` (file facts) and adds catalogue fields from a
loaded frame plus a labelled LLM diskcache line. Display only.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Mapping

log = logging.getLogger(__name__)

__all__ = [
    "PRODUCT_SIDECAR_ROLES",
    "declared_store_path",
    "load_declared_yaml_rows",
    "named_store_status",
    "size_human",
]

_STORE_HINTS = ("filename", "type", "directory")

# CIP-0024 Class B: product-named interface keys that are not lynguine
# valid_data_types (retained on Interface; not joined by from_flow).
PRODUCT_SIDECAR_ROLES = {
    "grounds.yml": "grounds",
    "phrases.yml": "phrases",
    "turns.yml": "turns",
    "chunks.yml": "chunks",
    "codebook.parquet": "codebook",
    "documents.yml": "roster",
    "records.parquet": "pack",
    # Not ``scores:`` — referia dialect remaps that to output. Class A
    # pages keep scores.yml on ``data:``; Class B sidecars use ``grain:``.
    "scores.yml": "grain",
}


def size_human(n: int | float | None) -> str:
    """Human-readable byte count (KiB / MiB / GiB)."""
    value = float(n or 0)
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KiB", "MiB", "GiB"):
        value /= 1024.0
        if value < 1024:
            return f"{value:.1f} {unit}"
    value /= 1024.0
    return f"{value:.1f} TiB"


def _with_abs_directory(details: Any, base_directory: Any) -> Any:
    """Resolve a store's relative ``directory`` against the config folder."""
    directory = _store_get(details, "directory")
    if not base_directory or not directory or os.path.isabs(str(directory)):
        return details
    abs_dir = os.path.abspath(os.path.join(str(base_directory), str(directory)))
    if isinstance(details, dict):
        out = dict(details)
        out["directory"] = abs_dir
        return out
    return details


def _store_stat(details: Mapping, base_directory: Any = None) -> dict[str, Any]:
    details = _with_abs_directory(details, base_directory)
    try:
        from lynguine.access.io import store_stat
    except ImportError:
        store_stat = None
    if store_stat is not None:
        try:
            return dict(store_stat(details))
        except Exception:
            try:
                return dict(store_stat(dict(details)))
            except Exception:
                pass
    filename = str(_store_get(details, "filename") or "")
    directory = str(_store_get(details, "directory") or ".")
    path = filename if os.path.isabs(filename) else os.path.join(directory, filename)
    abs_path = os.path.abspath(path)
    codec = _store_get(details, "compress")
    if not codec and filename.endswith(".gz"):
        codec = "gzip"
    if not os.path.exists(abs_path):
        return {
            "path": abs_path,
            "exists": False,
            "mtime": None,
            "size_bytes": 0,
            "codec": codec,
            "logical_type": _store_get(details, "type"),
            "role": _store_get(details, "role"),
        }
    st = os.stat(abs_path)
    import datetime as _dt

    mtime = _dt.datetime.fromtimestamp(
        st.st_mtime, tz=_dt.datetime.now().astimezone().tzinfo
    )
    return {
        "path": abs_path,
        "exists": True,
        "mtime": mtime.isoformat(),
        "size_bytes": st.st_size,
        "codec": codec,
        "logical_type": _store_get(details, "type"),
        "role": _store_get(details, "role"),
    }


def _store_get(value: Any, key: str, default: Any = None) -> Any:
    """Read a store field from a dict or a lynguine Interface."""
    getter = getattr(value, "get", None)
    if callable(getter):
        return getter(key, default)
    if isinstance(value, Mapping):
        return value.get(key, default)
    return default


def _is_store(value: Any) -> bool:
    """True when *value* looks like an Access store spec.

    lynguine ``Interface`` is dict-like but is not a ``collections.abc.Mapping``,
    so ``isinstance(..., Mapping)`` would skip every store and leave the 04
    pane claiming output is absent.
    """
    return any(
        _store_get(value, key) not in (None, "") for key in _STORE_HINTS
    )


def _iter_interface_items(interface: Any):
    items = getattr(interface, "items", None)
    if callable(items):
        try:
            yield from items()
            return
        except TypeError:
            pass
    if isinstance(interface, Mapping):
        yield from interface.items()


def _frame_catalogue(frame: Any) -> dict[str, Any]:
    if frame is None:
        return {}
    columns_attr = getattr(frame, "columns", None)
    columns = [str(c) for c in list(columns_attr)] if columns_attr is not None else []
    index = getattr(getattr(frame, "index", None), "name", None)
    try:
        n_rows = int(len(frame))
    except TypeError:
        n_rows = None
    out: dict[str, Any] = {}
    if n_rows is not None:
        out["n_rows"] = n_rows
    if columns:
        out["columns"] = columns
    if index:
        out["index"] = str(index)
    return out


def declared_store_path(
    interface: Mapping | None,
    role: str,
    *,
    base_directory: Any = None,
) -> str | None:
    """Absolute path for a named interface store, or ``None`` if absent."""
    if interface is None or not role:
        return None
    details = _store_get(interface, role)
    if not _is_store(details):
        return None
    if base_directory is None:
        base_directory = _store_get(interface, "base_directory") or getattr(
            interface, "directory", None
        )
    entry = _store_stat(details, base_directory=base_directory)
    path = entry.get("path")
    return str(path) if path else None


def load_declared_yaml_rows(
    interface: Mapping | None,
    role: str,
    *,
    base_directory: Any = None,
) -> list[dict] | None:
    """Load a YAML list store declared on *interface* under *role*.

    Returns ``None`` when the role is missing or not a store (caller may
    fall back). Returns ``[]`` when the file is absent or not a list.
    """
    path = declared_store_path(
        interface, role, base_directory=base_directory
    )
    if path is None:
        return None
    if not os.path.exists(path):
        return []
    import yaml

    try:
        from yaml import CSafeLoader as SafeLoader
    except ImportError:
        from yaml import SafeLoader
    with open(path, encoding="utf-8") as handle:
        data = yaml.load(handle, Loader=SafeLoader)
    return data if isinstance(data, list) else []


def _mixed_settings_entry(interface: Any, data: Any) -> dict[str, Any] | None:
    """CIP-0030: columns of this stage filled with more than one combination of settings."""
    directory = getattr(interface, "directory", None)
    user_file = getattr(interface, "user_file", None)
    if not isinstance(directory, (str, os.PathLike)) or not isinstance(user_file, str) or not user_file:
        return None
    from ..provenance import mixed_settings_status

    try:
        return mixed_settings_status(Path(directory) / user_file, data)
    except Exception as exc:
        log.warning("Could not read row records for store status: %s", exc)
        return None


def named_store_status(
    interface: Mapping | None,
    data: Any = None,
    llm_cache_dir: str | None = None,
    candidates_used: list[str] | tuple[str, ...] | None = None,
    **_kwargs,
) -> dict[str, Any]:
    """Mapping of named Access stores → file facts + catalogue.

    Does not dump cell values (payloads, embeddings, unit text).
    """
    status: dict[str, Any] = {}
    base = None
    if interface is not None:
        base = _store_get(interface, "base_directory") or getattr(
            interface, "directory", None
        )
    if interface:
        for key, details in _iter_interface_items(interface):
            if not _is_store(details):
                continue
            entry = _store_stat(details, base_directory=base)
            entry["size_human"] = size_human(entry.get("size_bytes"))
            declared = _store_get(details, "columns")
            if declared:
                entry.setdefault("columns", [str(c) for c in list(declared)])
            index = _store_get(details, "index")
            if index:
                entry.setdefault("index", str(index))
            entry.setdefault("role", key)
            if key in {"input", "output", "cache", "data"}:
                cat = _frame_catalogue(data)
                if "n_rows" in cat:
                    entry["n_rows"] = cat["n_rows"]
                if cat.get("columns") and "columns" not in entry:
                    entry["columns"] = cat["columns"]
                if cat.get("index") and "index" not in entry:
                    entry["index"] = cat["index"]
            status[str(key)] = entry
    if llm_cache_dir:
        exists = os.path.isdir(llm_cache_dir)
        status["llm_diskcache"] = {
            "label": "API cost cache; not analysis state",
            "path": os.path.abspath(llm_cache_dir),
            "exists": exists,
            "size_bytes": 0,
            "size_human": "—",
        }
    mixed = _mixed_settings_entry(interface, data)
    if mixed:
        status["mixed_settings"] = mixed
    if candidates_used:
        names = [str(name) for name in candidates_used if str(name)]
        if names:
            status["candidates_used"] = {
                "label": "Unadmitted candidate compute invoked",
                "names": names,
            }
    return status
