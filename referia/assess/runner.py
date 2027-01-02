"""Shared batch populate runner and cross-process study-root run coordination (CIP-002D).

This module has **no FastAPI dependency** so both the web routes
(``_run_populate_all_and_respond``, ``_get_cached_reviewer``, ``/save``) and
headless pipeline execution (``referia run`` and ``RunButton``) share one
implementation of:

1. Candidate row classification (``skip_filled``, ``skip_empty``, ticked
   ``refresh_if`` checkboxes, ``force_refresh``), batching, concurrency
   dispatch (``run_populate`` / ``run_populate_batch``), ``refresh_if``
   reset on success, and post-batch flushing.
2. Dry-run planning counts (including filled rows whose ``refresh_if`` box is
   ticked) and external-effect inspection from compute registry entries.
3. Study-root lock files (``.referia-run/lock.json`` with dead-PID recovery),
   disk run markers (``.referia-run/marker.json`` for invalidating server page
   caches across processes), and stage completion tracking for the web Save
   guard.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field as dc_field, replace as dataclass_replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from referia.config.compute_rules import uses_memo

from .row_records import collect_row_records

log = logging.getLogger(__name__)

RUN_RUNTIME_DIRNAME = ".referia-run"
RUN_LOCK_FILENAME = "lock.json"
RUN_MARKER_FILENAME = "marker.json"
RUN_STATUS_FILENAME = "status.json"
RUN_STOP_FILENAME = "stop.json"
STOP_MODES = ("after_batch", "now")

_ARG_UNSET = object()


def _checkbox_checked(value: Any) -> bool:
    """Whether a Checkbox/Flag cell evaluates as checked."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and math.isnan(value):
        return False
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("true", "1", "yes"):
        return True
    if text in ("false", "0", "no", ""):
        return False
    return bool(value)


def _arg_flag(spec: dict, key: str, *, default: bool = False) -> bool:
    """Read a PopulateButton ``args`` boolean, with YAML-string tolerance."""
    raw = (spec.get("args") or {}).get(key, _ARG_UNSET)
    if raw is _ARG_UNSET or raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off", ""}:
        return False
    return default


def _populate_button_target(spec: dict) -> str:
    """Return the target field name for a ``PopulateButton`` spec."""
    args = spec.get("args", {}) or {}
    target = args.get("target")
    if target:
        return str(target)
    compute_field = (args.get("compute") or {}).get("field")
    if isinstance(compute_field, list):
        return str(spec.get("field") or (compute_field[0] if compute_field else ""))
    if compute_field:
        return str(compute_field)
    return str(spec.get("field") or "")


def _populate_target_filled(value: Any) -> bool:
    """True when a populate target already has a usable value (CIP-001D skip)."""
    if value is None:
        return False
    if isinstance(value, float) and value != value:
        return False
    if isinstance(value, str) and value.strip() == "":
        return False
    if isinstance(value, (list, dict, tuple)) and len(value) == 0:
        return False
    return True


def _populate_filled_key(spec: dict) -> str:
    """Nested dict key that counts as filled (e.g. ``embedding`` on phrases)."""
    raw = (spec.get("args") or {}).get("filled_key")
    if raw is None or raw is False:
        return ""
    return str(raw).strip()


def _nested_key_filled(value: Any, key: str) -> bool:
    """True when every dict in *value* has a filled *key*."""
    if isinstance(value, dict):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return False
    if not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        if not _populate_target_filled(item.get(key)):
            return False
    return True


def _populate_button_filled(spec: dict, value: Any) -> bool:
    """Whether this ``PopulateButton``'s target is already done."""
    key = _populate_filled_key(spec)
    if key:
        return _nested_key_filled(value, key)
    return _populate_target_filled(value)


def _populate_skip_filled(spec: dict) -> bool:
    """Populate-all skips filled rows (CIP-001D). ``false`` is Refresh all."""
    return _arg_flag(spec, "skip_filled", default=True)


def _populate_corpus_grain(spec: dict) -> bool:
    """True when the button computes over the whole table in one call.

    ``args.grain: corpus`` marks corpus-grain buttons (k-means, lens grouping,
    shared structure). Their compute reads whole columns and writes singleton
    outputs, so a run visits one row rather than every row of the stage.
    """
    raw = (spec.get("args") or {}).get("grain")
    return isinstance(raw, str) and raw.strip().lower() == "corpus"


def _populate_refresh_if_field(spec: dict) -> str:
    """Checkbox field that re-enables a ``PopulateButton`` on a filled row."""
    raw = (spec.get("args") or {}).get("refresh_if")
    if raw is None or raw is False:
        return ""
    return str(raw).strip()


def _populate_skip_empty_field(spec: dict) -> str:
    """Column that must hold at least one item before populate can run."""
    raw = (spec.get("args") or {}).get("skip_empty")
    if raw is None or raw is False:
        return ""
    return str(raw).strip()


def _populate_input_nonempty(value: Any) -> bool:
    """True when *value* has at least one classifiable item."""
    if value is None:
        return False
    try:
        if value != value:
            return False
    except Exception:
        pass
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return False
        if text[:1] in "[{":
            try:
                value = json.loads(text)
            except Exception:
                return True
        else:
            return True
    if isinstance(value, dict):
        return bool(value)
    try:
        items = list(value)
    except TypeError:
        return bool(value)
    for item in items:
        if isinstance(item, dict) and item:
            return True
        if item:
            return True
    return False


# ---------------------------------------------------------------------------
# Populate compute spec & row-selection helpers
# ---------------------------------------------------------------------------


def build_populate_compute_spec(btn_spec: dict, field: str) -> dict | list | None:
    """Extract or construct a compute spec from a ``PopulateButton`` widget spec."""
    args = btn_spec.get("args", {}) or {}
    compute_spec = args.get("compute")
    target = args.get("target", field)

    if compute_spec is None:
        top_fn = btn_spec.get("function")
        if top_fn:
            view_args = {
                k: ({"display": v} if isinstance(v, str) else v)
                for k, v in args.items()
            }
            compute_spec = {
                "field": target,
                "function": top_fn,
                "view_args": view_args,
                "refresh": True,
            }

    return compute_spec


def compute_output_fields(compute_spec: Any, default_target: str) -> list[str]:
    """Collect output field names from a dict or list compute spec."""
    if isinstance(compute_spec, list):
        cols: list[str] = []
        for step in compute_spec:
            if isinstance(step, dict):
                cols.extend(compute_output_fields(step, default_target))
        seen: set[str] = set()
        out: list[str] = []
        for col in cols:
            if not col or col == "_" or col in seen:
                continue
            seen.add(col)
            out.append(col)
        return out or [str(default_target)]
    if isinstance(compute_spec, dict):
        compute_fields = compute_spec.get("field", default_target)
        if isinstance(compute_fields, list):
            return [str(c) for c in compute_fields if c and c != "_"] or [
                str(default_target)
            ]
        return [str(compute_fields)] if compute_fields else [str(default_target)]
    return [str(default_target)]


def populate_batch_size(spec: dict) -> int:
    """Return ``args.batch`` (default 10). ``0`` means unbounded this batch."""
    raw = (spec.get("args") or {}).get("batch")
    if raw is None or raw == "":
        return 10
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 10
    return n if n >= 0 else 10


def populate_concurrency(spec: dict) -> int:
    """Return ``args.concurrency`` (default 1, serial) for populate-all (CIP-002B)."""
    raw = (spec.get("args") or {}).get("concurrency")
    if raw is None:
        return 1
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return 1
    return n if n >= 1 else 1


def value_is_filled(value: Any, spec: dict | None = None) -> bool:
    """True when a populate target already has a usable value (CIP-001D skip)."""
    if spec:
        return _populate_button_filled(spec, value)
    return _populate_target_filled(value)


def column_series(reviewer: Any, column: str):
    """Return a partition ``Series`` for *column* without joining every flow."""
    data = getattr(reviewer, "_data", None)
    store = getattr(data, "_d", None)
    if not isinstance(store, dict):
        return None
    for frame in store.values():
        try:
            cols = getattr(frame, "columns", [])
            if column in cols:
                return frame[column]
        except Exception:
            continue
    return None


def count_filled_target(
    reviewer: Any, column: str, working: list, spec: dict | None = None
) -> int | None:
    """Count how many indices in *working* already have a filled target."""
    if not column or not working:
        return 0 if working == [] and column else None
    series = column_series(reviewer, column)
    if series is None:
        return None
    try:
        values = series.reindex(working)
        iterable = values.tolist()
    except Exception:
        iterable = []
        for idx in working:
            try:
                iterable.append(series.loc[idx])
            except Exception:
                iterable.append(None)
    return sum(1 for val in iterable if value_is_filled(val, spec))


def count_empty_inputs(
    reviewer: Any,
    target: str,
    input_col: str,
    working: list,
    spec: dict | None = None,
) -> int:
    """Count rows in *working* that are unfilled and have nothing in *input_col*."""
    if not target or not input_col or not working:
        return 0
    targets = column_series(reviewer, target)
    inputs = column_series(reviewer, input_col)
    if targets is None or inputs is None:
        return 0
    try:
        target_vals = targets.reindex(working).tolist()
        input_vals = inputs.reindex(working).tolist()
    except Exception:
        return 0
    return sum(
        1
        for t_val, i_val in zip(target_vals, input_vals)
        if not value_is_filled(t_val, spec) and not _populate_input_nonempty(i_val)
    )


def refresh_if_checked(reviewer: Any, spec: dict) -> bool:
    """True when the per-row ``refresh_if`` checkbox is checked on active row."""
    field = _populate_refresh_if_field(spec)
    if not field:
        return False
    try:
        return _checkbox_checked(reviewer.get_value(field))
    except Exception:
        return False


def clear_refresh_if(reviewer: Any, spec: dict) -> None:
    """Uncheck ``refresh_if`` on active row after a successful populate."""
    field = _populate_refresh_if_field(spec)
    if not field:
        return
    try:
        reviewer.set_value(field, False)
    except Exception:
        log.debug("Could not clear refresh_if field %s", field)


def refresh_ticked_indices(reviewer: Any, spec: dict, working: list) -> set:
    """Return subset of *working* whose ``refresh_if`` checkbox is checked."""
    field = _populate_refresh_if_field(spec)
    if not field:
        return set()
    series = column_series(reviewer, field)
    if series is not None:
        try:
            values = series.reindex(working).tolist()
            return {i for i, val in zip(working, values) if _checkbox_checked(val)}
        except Exception:
            log.debug("Could not read refresh_if column %s in one pass", field)
    ticked = set()
    for idx in working:
        try:
            reviewer.set_index(idx)
        except Exception:
            continue
        if refresh_if_checked(reviewer, spec):
            ticked.add(idx)
    return ticked


def unfilled_working(
    reviewer: Any,
    column: str,
    working: list,
    spec: dict | None = None,
    refresh: set | None = None,
) -> tuple[list, int] | None:
    """Split *working* into candidate indices to run and pre-filled skip count."""
    if not column:
        return None
    series = column_series(reviewer, column)
    if series is None:
        return None
    try:
        values = series.reindex(working).tolist()
    except Exception:
        return None
    unfilled = []
    n_filled = 0
    for idx, val in zip(working, values):
        if value_is_filled(val, spec) and not (refresh and idx in refresh):
            n_filled += 1
        else:
            unfilled.append(idx)
    return unfilled, n_filled


def is_persisted_cache_target(reviewer: Any, target: str | None) -> bool:
    """True when *target* belongs to a cache partition backed by a configured store."""
    if not target:
        return False
    data = getattr(reviewer, "_data", None)
    if data is None:
        return False
    col = target
    name_map = getattr(data, "_name_column_map", None)
    if isinstance(name_map, dict) and col in name_map:
        col = name_map[col]
    get_col_type = getattr(data, "get_column_type", None)
    types_map = getattr(data, "types", None)
    iface = getattr(data, "interface", None)
    if not callable(get_col_type) or not isinstance(types_map, dict):
        return False
    try:
        col_type = get_col_type(col)
    except Exception:
        return False
    if not col_type or col_type not in types_map.get("cache", ()):
        return False
    return hasattr(iface, "__contains__") and col_type in iface


def _flushes_cache_only(reviewer: Any, target: str | None) -> bool:
    """Whether a batch flush for *target* saves the cache stores and nothing else."""
    return is_persisted_cache_target(reviewer, target) and callable(
        getattr(reviewer, "save_cache_flows", None)
    )


def records_saved_by_flush(
    reviewer: Any, target: str | None, records: Sequence[Any]
) -> list[Any]:
    """The *records* whose every field a batch flush for *target* has put on disk.

    A flush for a cache target saves only the cache stores, so a compute that
    also writes an output field is not fully saved until the stage is.
    """
    if not _flushes_cache_only(reviewer, target):
        return list(records)
    return [
        r
        for r in records
        if all(
            f == "_" or is_persisted_cache_target(reviewer, f)
            for f in r.fields.split(", ")
        )
    ]


def flush_after_populate_batch(
    reviewer: Any,
    target: str | None = None,
    *,
    on_error: Callable[[Exception, str | None], None] | None = None,
) -> bool:
    """Flush modified stores to disk after a populate batch (CIP-001D)."""
    flush = None
    if _flushes_cache_only(reviewer, target):
        flush = reviewer.save_cache_flows
    if flush is None:
        flush = getattr(reviewer, "save_flows", None)
    if not callable(flush):
        return True
    try:
        flush()
    except Exception as exc:
        if on_error is not None:
            on_error(exc, target)
        else:
            log.exception("Populate batch flush failed (target=%r)", target)
        return False
    return True


# ---------------------------------------------------------------------------
# Results whose input is now empty
# ---------------------------------------------------------------------------

# Effects that a check may have to be run again while rows are counted.
_CHECK_EFFECTS = frozenset({"pure", "pure-seeded", "read-io"})


@dataclass(frozen=True)
class EmptyInputResults:
    """Rows that hold a result although their ``skip_empty`` input is empty."""

    to_clear: list[Any] = dc_field(default_factory=list)
    kept: list[Any] = dc_field(default_factory=list)


def _column_values(reviewer: Any, column: str, indices: Sequence[Any]) -> list[Any]:
    """Stored values of *column* at *indices*, or ``None`` where there is none."""
    series = column_series(reviewer, column)
    if series is not None:
        try:
            return series.reindex(list(indices)).tolist()
        except Exception:
            log.debug("Could not read column %s in one pass", column)
    values = []
    for idx in indices:
        try:
            reviewer.set_index(idx)
            values.append(reviewer.get_value(column))
        except Exception:
            values.append(None)
    return values


def _clearable_fields(reviewer: Any, field: str, btn_spec: dict) -> list[str]:
    """Fields that the button's compute writes and that clearing a row may empty."""
    spec = build_populate_compute_spec(btn_spec, field)
    if spec is None:
        return []
    data = getattr(reviewer, "_data", None)
    ismutable = getattr(data, "ismutable", None)
    isseries = getattr(data, "isseries", None)
    leave = {_populate_refresh_if_field(btn_spec), _populate_skip_empty_field(btn_spec)}
    fields = []
    for name in compute_output_fields(spec, _populate_button_target(btn_spec)):
        if name in leave:
            continue
        try:
            # A series has several entries for a row, and the input covers only one.
            if (callable(ismutable) and not ismutable(name)) or (
                callable(isseries) and isseries(name)
            ):
                continue
        except Exception:
            continue
        fields.append(name)
    return fields


def _refresh_checks(reviewer: Any, column: str) -> list[dict]:
    """The computes that the stage runs on load and that write *column*."""
    interface = getattr(reviewer, "_interface", None)
    specs: list[Any] = []
    try:
        if interface is not None and "compute" in interface:
            specs.append(interface["compute"])
    except TypeError:
        pass
    precompute = getattr(getattr(reviewer, "_data", None), "_precompute", None)
    if isinstance(precompute, list):
        specs.append(precompute)
    return [
        step
        for spec in specs
        for step in _iter_compute_steps(spec)
        if column in compute_output_fields(step, "")
    ]


def _check_marks_row(reviewer: Any, step: dict, column: str) -> bool:
    """Whether *step*, run again without writing, ticks *column* on the active row.

    The check is not told whether the box is ticked now, because a check may
    keep a tick that someone made by hand. The answer is ``False`` if that
    cannot be hidden from it, if it may call a service, or if it fails.
    """
    compute = reviewer._data._compute
    plan = compute.plan(reviewer._data, {**step, "refresh": True, "on_error": "raise"})
    if plan is None or plan.needs_context or plan.effect not in _CHECK_EFFECTS:
        return False
    row_args = step.get("row_args")
    row_args = row_args if isinstance(row_args, Mapping) else {}
    hidden = {name: False for name, source in row_args.items() if source == column}
    if not set(hidden) <= set(plan.kwargs):
        return False
    others = [v for k, v in step.items() if k.endswith("args") and k != "row_args"]
    if re.search(rf"\b{re.escape(column)}\b", json.dumps(others, default=str)):
        return False
    outcome = compute.call(dataclass_replace(plan, kwargs={**plan.kwargs, **hidden}))
    if not outcome.ok:
        return False
    if not plan.multi_output:
        return _checkbox_checked(outcome.value)
    return _checkbox_checked(list(outcome.value)[list(plan.columns).index(column)])


def marked_by_check(reviewer: Any, spec: dict) -> bool:
    """True when a check the stage declares marks the active row out of date.

    The stored ``refresh_if`` value does not say who ticked it, so the checks
    that write it are run again and nothing is stored.
    """
    column = _populate_refresh_if_field(spec)
    if not column:
        return False
    original = os.getcwd()
    try:
        directory = getattr(reviewer, "_directory", None)
        if isinstance(directory, (str, Path)):
            os.chdir(directory)
        for step in _refresh_checks(reviewer, column):
            try:
                if _check_marks_row(reviewer, step, column):
                    return True
            except Exception:
                log.debug("Could not run the check for %s again", column, exc_info=True)
    finally:
        os.chdir(original)
    return False


def find_empty_input_results(
    reviewer: Any,
    field: str,
    btn_spec: dict,
    indices: Sequence[Any],
    *,
    ticked: set,
    force_refresh: bool = False,
) -> EmptyInputResults:
    """Find rows that would run, but whose input is empty and which hold a result.

    A row is to be cleared when its box is ticked and the stage's own check
    marks it. Otherwise a person may have ticked it or typed the result, so it
    is kept. Moves the active row. A ``grain: corpus`` button has no such rows,
    because its result belongs to the whole table.
    """
    input_col = _populate_skip_empty_field(btn_spec)
    if not input_col or _populate_corpus_grain(btn_spec):
        return EmptyInputResults()
    every_row = force_refresh or not _populate_skip_filled(btn_spec)
    rows = [idx for idx in indices if every_row or idx in ticked]
    if not rows:
        return EmptyInputResults()
    rows = [
        idx
        for idx, value in zip(rows, _column_values(reviewer, input_col, rows))
        if not _populate_input_nonempty(value)
    ]
    fields = _clearable_fields(reviewer, field, btn_spec) if rows else []
    columns = [_column_values(reviewer, name, rows) for name in fields]
    found = EmptyInputResults()
    for pos, idx in enumerate(rows):
        if not any(_populate_target_filled(values[pos]) for values in columns):
            continue
        marked = False
        if idx in ticked:
            try:
                reviewer.set_index(idx)
                marked = marked_by_check(reviewer, btn_spec)
            except Exception:
                log.debug("Could not check row %r", idx, exc_info=True)
        (found.to_clear if marked else found.kept).append(idx)
    return found


def clear_empty_input_result(reviewer: Any, field: str, btn_spec: dict) -> None:
    """Empty every field the button writes on the active row, then untick its box.

    Writes as a compute does, without edit timestamps, and calls no compute.
    """
    data = reviewer._data
    for name in _clearable_fields(reviewer, field, btn_spec):
        data.set_column(name)
        data.set_value(None)
    clear_refresh_if(reviewer, btn_spec)


# ---------------------------------------------------------------------------
# Compute effect inspection & dry-run planning
# ---------------------------------------------------------------------------


def _iter_compute_steps(compute_spec: Any):
    if isinstance(compute_spec, dict):
        yield compute_spec
    elif isinstance(compute_spec, list):
        for step in compute_spec:
            if isinstance(step, dict):
                yield from _iter_compute_steps(step)


def _compute_registry(reviewer: Any) -> dict[str, Mapping[str, Any]] | None:
    """Compute functions registered for *reviewer* by name, or ``None`` if unreadable."""
    data = getattr(reviewer, "_data", None)
    compute_obj = getattr(data, "_compute", None) if data is not None else None
    list_fn = getattr(compute_obj, "_compute_functions_list", None)
    if not callable(list_fn):
        return None
    try:
        return {
            str(entry["name"]): entry
            for entry in list_fn() or []
            if isinstance(entry, Mapping) and entry.get("name")
        }
    except Exception:
        log.debug("Could not inspect compute function registry", exc_info=True)
        return None


# Built-in functions that declare no effect and work only on local files and
# values. Previews name them as unknown, but do not ask anyone to confirm them.
LOCAL_BUILTIN_FUNCTIONS = frozenset({
    "audit_extract_anonymisation",
    "document_segment",
    "extract_form_fields",
    "extract_paper_frontmatter",
    "extract_references",
    "pdf_label_values",
    "pdf_outline_ranges",
    "render_liquid",
    "split_paragraph_units",
    "today",
})


def _compute_function_names(compute_spec: Any) -> list[str]:
    """Every function *compute_spec* calls, once each, in order.

    Covers each step's ``function`` and its ``function_args``, which are looked
    up the same way. A name can still be an unexpanded template.
    """
    found: dict[str, None] = {}
    for step in _iter_compute_steps(compute_spec):
        function_args = step.get("function_args")
        names = [step.get("function")]
        if isinstance(function_args, Mapping):
            names.extend(function_args.values())
        for name in names:
            fname = str(name or "").strip()
            if fname:
                found[fname] = None
    return list(found)


def unregistered_compute_functions(reviewer: Any, compute_spec: Any) -> list[str]:
    """Functions *compute_spec* names that the selected compute profile lacks.

    Returns nothing when the registry cannot be read, and ignores names that
    are still unexpanded templates.
    """
    registry = _compute_registry(reviewer)
    if registry is None:
        return []
    return [
        name
        for name in _compute_function_names(compute_spec)
        if "{" not in name and name not in registry
    ]


def _function_effects(reviewer: Any, compute_spec: Any) -> dict[str, str | None]:
    """The effect of each function *compute_spec* calls, ``None`` where not known.

    An undeclared ``llm_`` function counts as external. A function that the
    profile lacks is left out: it cannot run, and is reported as unregistered.
    """
    registry = _compute_registry(reviewer)
    effects: dict[str, str | None] = {}
    for name in _compute_function_names(compute_spec):
        effect = (registry or {}).get(name, {}).get("effect")
        if isinstance(effect, str) and effect:
            effects[name] = effect
        elif name.startswith("llm_"):
            effects[name] = "external"
        elif registry is None or name in registry or "{" in name:
            effects[name] = None
    return effects


def populate_compute_effects(reviewer: Any, compute_spec: Any) -> set[str]:
    """Return the vongole/lynguine ``effect`` classes of *compute_spec*.

    Includes ``unknown`` if it calls a function that declares none (see
    :func:`compute_functions_with_unknown_effect`).
    """
    return {e or "unknown" for e in _function_effects(reviewer, compute_spec).values()}


def compute_functions_with_unknown_effect(reviewer: Any, compute_spec: Any) -> list[str]:
    """Functions *compute_spec* calls that do not say what they affect."""
    return [n for n, e in _function_effects(reviewer, compute_spec).items() if e is None]


def compute_spec_has_external_effect(reviewer: Any, compute_spec: Any) -> bool:
    """True when any function *compute_spec* calls has ``effect == 'external'``."""
    return "external" in populate_compute_effects(reviewer, compute_spec)


# Built-in functions that declare no effect and work only on local files and
# values. Any other function without one is treated as unknown, not as harmless.
LOCAL_BUILTIN_FUNCTIONS = frozenset({
    "audit_extract_anonymisation",
    "document_segment",
    "extract_form_fields",
    "extract_paper_frontmatter",
    "extract_references",
    "pdf_label_values",
    "pdf_outline_ranges",
    "render_liquid",
    "split_paragraph_units",
    "today",
})


def _has_unknown_effect(reviewer: Any, compute_spec: Any) -> bool:
    """True when some function in *compute_spec* does not say what it may affect."""
    registry = _compute_registry(reviewer) or {}
    for step in _iter_compute_steps(compute_spec):
        fname = str(step.get("function") or "").strip()
        if not fname or fname.startswith("llm_") or fname in LOCAL_BUILTIN_FUNCTIONS:
            continue  # llm_ functions count as external
        if not (registry.get(fname) or {}).get("effect"):
            return True
    return False


# ---------------------------------------------------------------------------
# Top-level compute for every record
# ---------------------------------------------------------------------------


@dataclass
class RecordUpdates:
    """Records whose top-level ``compute:`` could not be worked out (CIP-002D)."""

    # Record -> the exception that its compute raised.
    failures: dict[Any, Exception] = dc_field(default_factory=dict)
    # Record -> functions that failed and stored an empty value (``on_error: empty``).
    emptied: dict[Any, list[str]] = dc_field(default_factory=dict)
    # Functions that may call a service, so ran for the first record only.
    left_out: list[str] = dc_field(default_factory=list)

    def warnings(self) -> list[str]:
        """What a person should know, apart from the failures."""
        found = []
        if self.emptied:
            names = sorted({name for functions in self.emptied.values() for name in functions})
            found.append(
                f"compute: {', '.join(names)} failed for {len(self.emptied)} record(s) and stored "
                f"an empty value, so their results may be out of date: {name_rows(list(self.emptied))}"
            )
        if self.left_out:
            found.append(
                f"compute: {', '.join(self.left_out)} ran for the first record only, because it is "
                "external or does not declare its effect; the others may be out of date. Use a button"
            )
        return found


def _keeps_value_current(entry: Mapping[str, Any]) -> bool:
    """Whether a top-level *entry* keeps a value up to date, and does not only fill in a blank.

    These have ``refresh: true`` or ``memo: inputs`` (CIP-0044, rule 5). One that
    adds to a value, or has no ``field``, has no value to keep.
    """
    if not entry.get("field") or entry.get("mode", "replace") != "replace":
        return False
    return bool(
        entry.get("refresh")
        or entry.get("skip_if_inputs_unchanged") is True
        or uses_memo(entry)
    )


def update_every_record(reviewer: Any) -> RecordUpdates:
    """Bring the values that the top-level ``compute:`` keeps current up to date.

    Opening a stage does this for its first record, or for all in an
    ``inline_list``. A run opens no pages, so it does the rest here, before the
    first button. Entries that only fill in blanks are left alone, because they
    would date records that nobody has opened. So are those that may call an
    external service, which are named in the result.
    """
    updates = RecordUpdates()
    interface = getattr(reviewer, "_interface", None)
    try:
        if interface is None or "compute" not in interface:
            return updates
    except TypeError:
        return updates
    entries = [e for e in _iter_compute_steps(interface["compute"]) if _keeps_value_current(e)]
    if not entries:
        return updates
    if reviewer.get_display_layout() != "inline_list":
        rest = [idx for idx in reviewer.index_list() if idx != reviewer.get_index()]
        local = []
        for entry in entries:
            unsafe = [
                name for name, effect in _function_effects(reviewer, entry).items()
                if effect == "external" or (effect is None and name not in LOCAL_BUILTIN_FUNCTIONS)
            ]
            if not unsafe:
                local.append(entry)
            elif rest:
                updates.left_out += [name for name in unsafe if name not in updates.left_out]
        if rest and local:
            updates.failures = reviewer.run_compute_for_records(rest, local)
    kept_current = {str(entry.get("function")) for entry in entries}
    for idx, names in reviewer.compute_failures().items():
        names = [name for name in names if name in kept_current]
        if names and idx not in updates.failures:
            updates.emptied[idx] = names
    return updates


@dataclass(frozen=True)
class BulkQuestion:
    """What to tell someone before a populate-all runs on many rows."""

    n_rows: int
    filtered: bool
    external: bool = False
    unknown: bool = False
    n_replaced: int = 0
    note: str = ""


def populate_all_question(
    reviewer: Any,
    field: str,
    btn_spec: dict,
    indices: Sequence[Any],
    *,
    overwrite_seen: set[str] | None = None,
) -> BulkQuestion | None:
    """What to ask before running *btn_spec* on *indices*; ``None`` to go ahead.

    Asks when more rows than one batch would run and the work has an external
    effect, has an effect that is not known, or replaces results. ``args.confirm``
    changes this: ``false`` never asks, ``true`` asks for two rows or more, and
    a text is a reason to ask that is shown with the question.

    Reads whole columns and does not visit rows, which on a long list would take
    longer than the first batch.
    """
    confirm = (btn_spec.get("args") or {}).get("confirm")
    always = confirm is True
    note = ""
    if isinstance(confirm, str):
        text = confirm.strip()
        if text.lower() in {"false", "no", "off"}:
            confirm = False
        elif text.lower() in {"true", "yes", "on"}:
            always = True
        else:
            note = text
    if confirm is False:
        return None

    working = list(indices)
    rows = working[:1] if _populate_corpus_grain(btn_spec) else working
    target = _populate_button_target(btn_spec)
    n_replaced = 0
    if _populate_skip_filled(btn_spec):
        ticked = refresh_ticked_indices(reviewer, btn_spec, rows)
        split = unfilled_working(reviewer, target, rows, btn_spec, refresh=ticked)
        if split is not None:
            rows = split[0]
    else:
        seen = overwrite_seen or set()
        rows = [idx for idx in rows if str(idx) not in seen]
    skip_empty = _populate_skip_empty_field(btn_spec)
    inputs = column_series(reviewer, skip_empty) if skip_empty else None
    if inputs is not None:
        # Not count_empty_inputs: that finds none until the target column exists.
        try:
            values = inputs.reindex(rows).tolist()
            rows = [i for i, v in zip(rows, values) if _populate_input_nonempty(v)]
        except Exception:
            log.debug("Could not read input column %s in one pass", skip_empty)
    n_rows = len(rows)
    if not _populate_skip_filled(btn_spec):
        n_replaced = count_filled_target(reviewer, target, rows, btn_spec) or 0

    threshold = 1 if always else (populate_batch_size(btn_spec) or 10)
    if n_rows <= threshold:
        return None
    compute_spec = build_populate_compute_spec(btn_spec, field)
    external = compute_spec_has_external_effect(reviewer, compute_spec)
    unknown = not external and _has_unknown_effect(reviewer, compute_spec)
    if not (always or external or unknown or n_replaced or note):
        return None
    try:
        filtered = len(working) < len(list(reviewer.index_list()))
    except Exception:
        filtered = True
    return BulkQuestion(
        n_rows=n_rows,
        filtered=filtered,
        external=external,
        unknown=unknown,
        n_replaced=n_replaced,
        note=note,
    )


@dataclass(frozen=True)
class PopulatePlanSummary:
    """Dry-run row classification and effect summary for one ``PopulateButton``."""

    field: str
    label: str
    target: str
    n_total: int
    n_to_run: int
    n_ticked_refresh: int
    n_skipped_filled: int
    n_empty_inputs: int
    has_external_effect: bool
    effects: tuple[str, ...]
    indices_to_run: list[Any] = dc_field(default_factory=list)
    # Functions the button calls that the selected compute profile lacks.
    unregistered: tuple[str, ...] = ()
    # Rows with a result but no input: the run empties the first and keeps the second.
    to_clear: list[Any] = dc_field(default_factory=list)
    kept: list[Any] = dc_field(default_factory=list)
    # Functions the button calls that declare no effect, so may call a service.
    unknown_effects: tuple[str, ...] = ()


def plan_populate_button(
    reviewer: Any,
    field: str,
    btn_spec: dict,
    *,
    indices: Sequence[Any] | None = None,
    force_refresh: bool = False,
    overwrite_seen: set[str] | None = None,
) -> PopulatePlanSummary:
    """Inspect which rows *btn_spec* would execute without running any compute.

    Defaults *indices* to ``reviewer.index_list()`` (every row, ignoring any
    active UI filters). Counts filled rows whose ``refresh_if`` checkbox is
    ticked in ``n_ticked_refresh`` as well as ``n_to_run`` (CIP-002D). Rows
    whose result would be emptied or kept because they have no input are in
    ``to_clear`` and ``kept``.
    """
    compute_spec = build_populate_compute_spec(btn_spec, field)
    label = str((btn_spec.get("args") or {}).get("description") or field or "Populate")
    target = _populate_button_target(btn_spec)
    skip_filled = False if force_refresh else _populate_skip_filled(btn_spec)
    skip_empty = _populate_skip_empty_field(btn_spec)
    seen = set(overwrite_seen or ())
    effects = tuple(sorted(populate_compute_effects(reviewer, compute_spec)))
    has_external = "external" in effects

    if compute_spec is None:
        return PopulatePlanSummary(
            field=str(field),
            label=label,
            target=target,
            n_total=0,
            n_to_run=0,
            n_ticked_refresh=0,
            n_skipped_filled=0,
            n_empty_inputs=0,
            has_external_effect=False,
            effects=effects,
            indices_to_run=[],
        )

    all_rows = list(reviewer.index_list()) if indices is None else list(indices)
    if _populate_corpus_grain(btn_spec):
        all_rows = all_rows[:1]
    n_total = len(all_rows)
    saved = None
    try:
        saved = reviewer.get_index()
    except Exception:
        pass

    n_empty = (
        count_empty_inputs(reviewer, target, skip_empty, all_rows, btn_spec)
        if skip_empty
        else 0
    )
    n_skipped_filled = 0
    n_ticked_refresh = 0
    to_run: list[Any] = []
    no_input = EmptyInputResults()
    try:
        ticked = refresh_ticked_indices(reviewer, btn_spec, all_rows)
        no_input = find_empty_input_results(
            reviewer, field, btn_spec, all_rows, ticked=ticked, force_refresh=force_refresh
        )
        candidates = all_rows
        if skip_filled:
            split = unfilled_working(
                reviewer, target, all_rows, btn_spec, refresh=ticked
            )
            if split is not None:
                candidates, n_prefilled = split
                n_skipped_filled += n_prefilled

        for idx in candidates:
            try:
                reviewer.set_index(idx)
                current = reviewer.get_value(target)
            except Exception:
                current = None
            idx_key = str(idx)
            is_filled = value_is_filled(current, btn_spec)
            if skip_filled:
                if is_filled and idx not in ticked:
                    n_skipped_filled += 1
                    continue
            elif idx_key in seen:
                n_skipped_filled += 1
                continue

            if skip_empty:
                try:
                    points = reviewer.get_value(skip_empty)
                except Exception:
                    points = None
                if not _populate_input_nonempty(points):
                    continue

            if skip_filled and is_filled and idx in ticked:
                n_ticked_refresh += 1
            to_run.append(idx)
    finally:
        if saved is not None:
            try:
                reviewer.set_index(saved)
            except Exception:
                pass

    return PopulatePlanSummary(
        field=str(field),
        label=label,
        target=target,
        n_total=n_total,
        n_to_run=len(to_run),
        n_ticked_refresh=n_ticked_refresh,
        n_skipped_filled=n_skipped_filled,
        n_empty_inputs=n_empty,
        has_external_effect=has_external,
        effects=effects,
        indices_to_run=to_run,
        unregistered=tuple(unregistered_compute_functions(reviewer, compute_spec)),
        unknown_effects=tuple(compute_functions_with_unknown_effect(reviewer, compute_spec)),
        to_clear=no_input.to_clear,
        kept=no_input.kept,
    )


# ---------------------------------------------------------------------------
# Batch & full-stage execution
# ---------------------------------------------------------------------------


@dataclass
class PopulateBatchResult:
    """Outcome of running one batch (or all batches) of a ``PopulateButton``."""

    field: str
    label: str
    target: str
    n_total: int
    n_ok: int = 0
    n_fail: int = 0
    n_skipped: int = 0
    n_classified: int = 0
    n_empty: int = 0
    n_attempted: int = 0
    populated: list[Any] = dc_field(default_factory=list)
    failures: dict[Any, Exception] = dc_field(default_factory=dict)
    overwrite_seen: set[str] = dc_field(default_factory=set)
    saved_ok: bool = True
    has_more: bool = False
    missing_compute_spec: bool = False
    # Records of the applied rows. When ``saved_ok`` is false their values are
    # not on disk yet, so do not write them until a later save succeeds.
    records: list[Any] = dc_field(default_factory=list)
    stopped: bool = False
    # Rows with a result but no input: emptied, and left alone. Both are also
    # counted in ``n_skipped``.
    cleared: list[Any] = dc_field(default_factory=list)
    kept: list[Any] = dc_field(default_factory=list)


def _with_forced_refresh(compute_spec: Any) -> Any:
    """Return a shallow copy of *compute_spec* with ``refresh: True`` on each step."""
    if isinstance(compute_spec, dict):
        return {**compute_spec, "refresh": True}
    if isinstance(compute_spec, list):
        return [
            {**step, "refresh": True} if isinstance(step, dict) else step
            for step in compute_spec
        ]
    return compute_spec


def run_populate_step_batch(
    reviewer: Any,
    field: str,
    btn_spec: dict,
    *,
    indices: Sequence[Any] | None = None,
    batch_size: int | None = None,
    force_refresh: bool = False,
    overwrite_seen: set[str] | None = None,
    skip_indices: set[Any] | None = None,
    check_empty_inputs: bool = True,
    on_row_error: Callable[[Exception, str, Any], None] | None = None,
    on_flush_error: Callable[[Exception, str | None], None] | None = None,
) -> PopulateBatchResult:
    """Run at most one batch of *btn_spec* over *indices* and flush to disk.

    When *indices* is ``None``, runs over ``reviewer.index_list()`` (every row
    in the stage, ignoring UI filters). Web populate-all passes
    ``reviewer.working_indices()`` so browser filter bars continue to scope
    interactive clicks.

    Results whose input is now empty are cleared first if the stage's check
    marked the row (see :func:`find_empty_input_results`). They do not count
    towards the batch. *check_empty_inputs* is false for later batches of one run.
    """
    label = str((btn_spec.get("args") or {}).get("description") or "Populate")
    target = _populate_button_target(btn_spec)
    compute_spec = build_populate_compute_spec(btn_spec, field)
    if compute_spec is None:
        return PopulateBatchResult(
            field=str(field),
            label=label,
            target=target,
            n_total=0,
            missing_compute_spec=True,
        )
    if force_refresh:
        compute_spec = _with_forced_refresh(compute_spec)

    batch = populate_batch_size(btn_spec) if batch_size is None else int(batch_size)
    concurrency = populate_concurrency(btn_spec)
    skip_filled = False if force_refresh else _populate_skip_filled(btn_spec)
    skip_empty = _populate_skip_empty_field(btn_spec)
    seen: set[str] = set(overwrite_seen or ()) if not skip_filled else set()
    already_failed = set(skip_indices or ())

    working = list(reviewer.index_list()) if indices is None else list(indices)
    n_total = len(working)

    saved = None
    try:
        saved = reviewer.get_index()
    except Exception:
        pass

    n_empty = 0
    n_ok = 0
    n_fail = 0
    n_skipped = 0
    n_classified = 0
    n_attempted = 0
    populated: list[Any] = []
    failures_out: dict[Any, Exception] = {}
    to_run: list[Any] = []
    saved_ok = True
    records: list[Any] = []
    cleared: list[Any] = []
    kept: list[Any] = []

    try:
        candidates = working
        ticked = refresh_ticked_indices(reviewer, btn_spec, working)
        if check_empty_inputs:
            no_input = find_empty_input_results(
                reviewer, field, btn_spec, working, ticked=ticked, force_refresh=force_refresh
            )
            kept = no_input.kept
            for idx in no_input.to_clear:
                reviewer.set_index(idx)
                clear_empty_input_result(reviewer, field, btn_spec)
                ticked.discard(idx)
                cleared.append(idx)
        if skip_empty:
            n_empty = count_empty_inputs(reviewer, target, skip_empty, working, btn_spec)
        if skip_filled:
            split = unfilled_working(
                reviewer, target, working, btn_spec, refresh=ticked
            )
            if split is not None:
                candidates, n_prefilled = split
                n_skipped += n_prefilled
                n_classified += n_prefilled

        for idx in candidates:
            if idx in already_failed:
                continue
            try:
                reviewer.set_index(idx)
                current = reviewer.get_value(target)
            except Exception:
                current = None
            idx_key = str(idx)
            if skip_filled:
                if idx not in ticked and value_is_filled(current, btn_spec):
                    n_skipped += 1
                    n_classified += 1
                    continue
            elif idx_key in seen:
                n_skipped += 1
                n_classified += 1
                continue
            if skip_empty:
                try:
                    points = reviewer.get_value(skip_empty)
                except Exception:
                    points = None
                if not _populate_input_nonempty(points):
                    n_skipped += 1
                    continue
            if batch and n_attempted >= batch:
                break
            if concurrency > 1:
                to_run.append(idx)
            else:
                try:
                    with collect_row_records() as row_records:
                        reviewer.run_populate({"compute": compute_spec})
                    records.extend(row_records)
                    n_ok += 1
                    populated.append(idx)
                except Exception as exc:
                    n_fail += 1
                    failures_out[idx] = exc
                    if on_row_error is not None:
                        on_row_error(exc, str(field), idx)
                    else:
                        log.exception(
                            "Populate failed on field=%r index=%r", field, idx
                        )
            n_attempted += 1
            if not skip_filled:
                seen.add(idx_key)

        if to_run:
            try:
                with collect_row_records() as row_records:
                    batch_failures = reviewer.run_populate_batch(
                        to_run, {"compute": compute_spec}, concurrency=concurrency
                    )
            except Exception as exc:
                batch_failures = {idx: exc for idx in to_run}
            else:
                ok_keys = {str(idx) for idx in to_run if batch_failures.get(idx) is None}
                records.extend(r for r in row_records if r.index in ok_keys)
            for idx in to_run:
                exc = batch_failures.get(idx)
                if exc is None:
                    n_ok += 1
                    populated.append(idx)
                else:
                    n_fail += 1
                    failures_out[idx] = exc
                    if on_row_error is not None:
                        on_row_error(exc, str(field), idx)
                    else:
                        # Stored exceptions are outside any except block, so
                        # log.exception would record NoneType: None (CIP-0034).
                        log.error(
                            "Populate failed on field=%r index=%r",
                            field,
                            idx,
                            exc_info=exc,
                        )

        for idx in populated:
            if idx in ticked:
                reviewer.set_index(idx)
                clear_refresh_if(reviewer, btn_spec)

        n_classified += n_ok
        if n_ok or n_skipped:
            saved_ok = flush_after_populate_batch(
                reviewer, target=target, on_error=on_flush_error
            )
    finally:
        if saved is not None:
            try:
                reviewer.set_index(saved)
            except Exception:
                pass

    n_done = n_skipped + n_ok
    remaining = n_total - n_done
    has_more = (
        saved_ok
        and remaining > 0
        and not (n_ok == 0 and n_fail > 0)
        and n_attempted > 0
    )
    return PopulateBatchResult(
        field=str(field),
        label=label,
        target=target,
        n_total=n_total,
        n_ok=n_ok,
        n_fail=n_fail,
        n_skipped=n_skipped,
        n_classified=n_classified,
        n_empty=n_empty,
        n_attempted=n_attempted,
        populated=populated,
        failures=failures_out,
        overwrite_seen=seen,
        saved_ok=saved_ok,
        has_more=has_more,
        records=records,
        cleared=cleared,
        kept=kept,
    )


def run_populate_all_rows(
    reviewer: Any,
    field: str,
    btn_spec: dict,
    *,
    force_refresh: bool = False,
    on_batch: Callable[[PopulateBatchResult], None] | None = None,
    on_row_error: Callable[[Exception, str, Any], None] | None = None,
    on_flush_error: Callable[[Exception, str | None], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> PopulateBatchResult:
    """Run every eligible row of *btn_spec* across ``reviewer.index_list()``.

    Ignores UI session filters, executes in ``args.batch`` chunks flushing
    after each batch, and attempts any failing row at most once. A button with
    ``args.grain: corpus`` runs on the first row only.

    *should_stop* is asked after each batch that leaves rows to do; when it
    returns ``True`` the loop ends early and the result has ``stopped=True``.
    """
    all_rows = list(reviewer.index_list())
    if _populate_corpus_grain(btn_spec):
        all_rows = all_rows[:1]
    label = str((btn_spec.get("args") or {}).get("description") or "Populate")
    target = _populate_button_target(btn_spec)
    compute_spec = build_populate_compute_spec(btn_spec, field)
    if compute_spec is None:
        return PopulateBatchResult(
            field=str(field),
            label=label,
            target=target,
            n_total=len(all_rows),
            missing_compute_spec=True,
        )

    total_ok = 0
    total_fail = 0
    total_attempted = 0
    last_skipped = 0
    last_ok = 0
    last_classified = 0
    last_empty = 0
    all_populated: list[Any] = []
    all_failures: dict[Any, Exception] = {}
    all_records: list[Any] = []
    seen: set[str] = set()
    attempted_failed: set[Any] = set()
    cleared: list[Any] = []
    kept: list[Any] = []
    first = True
    saved_ok = True
    stopped = False

    while True:
        step = run_populate_step_batch(
            reviewer,
            field,
            btn_spec,
            indices=all_rows,
            force_refresh=force_refresh,
            overwrite_seen=seen,
            skip_indices=attempted_failed,
            check_empty_inputs=first,
            on_row_error=on_row_error,
            on_flush_error=on_flush_error,
        )
        if first:
            cleared, kept = step.cleared, step.kept
            first = False
        total_ok += step.n_ok
        total_fail += step.n_fail
        total_attempted += step.n_attempted
        last_skipped = step.n_skipped
        last_ok = step.n_ok
        last_classified = step.n_classified
        last_empty = step.n_empty
        all_populated.extend(step.populated)
        all_failures.update(step.failures)
        all_records.extend(step.records)
        attempted_failed.update(step.failures.keys())
        seen = set(step.overwrite_seen)
        saved_ok = step.saved_ok
        if on_batch is not None:
            on_batch(step)
        if not saved_ok or step.n_attempted == 0:
            break
        # Check if all non-failed rows are now accounted for.
        if step.n_skipped + step.n_ok + len(attempted_failed) >= len(all_rows):
            break
        if should_stop is not None and should_stop():
            stopped = True
            break

    return PopulateBatchResult(
        field=str(field),
        label=label,
        target=target,
        n_total=len(all_rows),
        n_ok=total_ok,
        n_fail=total_fail,
        # The last batch also counted the rows that earlier batches filled.
        n_skipped=max(0, last_skipped - (total_ok - last_ok)),
        n_classified=last_classified,
        n_empty=last_empty,
        n_attempted=total_attempted,
        populated=all_populated,
        failures=all_failures,
        overwrite_seen=seen,
        saved_ok=saved_ok,
        has_more=stopped,
        records=all_records,
        stopped=stopped,
        cleared=cleared,
        kept=kept,
    )


def rows_still_marked(
    reviewer: Any, btn_spec: dict, *, apart_from: Iterable[Any] = ()
) -> list[Any]:
    """Rows whose ``refresh_if`` box is ticked, in order, leaving out *apart_from*."""
    if not _populate_refresh_if_field(btn_spec):
        return []
    rows = list(reviewer.index_list())
    if _populate_corpus_grain(btn_spec):
        rows = rows[:1]
    ticked = refresh_ticked_indices(reviewer, btn_spec, rows) - set(apart_from)
    return [idx for idx in rows if idx in ticked]


def name_rows(indices: Sequence[Any], limit: int = 10) -> str:
    """The first *limit* row indices as text, and how many more there are."""
    text = ", ".join(str(idx) for idx in indices[:limit])
    more = len(indices) - limit
    return f"{text} and {more} more" if more > 0 else text


def kept_rows_warning(field: str, kept: Sequence[Any]) -> str:
    """Say which rows keep a result that no longer has an input, and why."""
    return (
        f"{field}: {len(kept)} row(s) have a result but no input, and it is kept because "
        f"no check marked it out of date: {name_rows(kept)}"
    )


# ---------------------------------------------------------------------------
# Cross-process study-root run lock, page-cache marker & Save guard (Task 4)
# ---------------------------------------------------------------------------


class RunAlreadyActiveError(RuntimeError):
    """Raised when attempting to start a pipeline run while one holds the lock."""

    def __init__(self, lock_info: Mapping[str, Any], study_root: Path):
        self.lock_info = dict(lock_info)
        self.study_root = study_root
        run_id = str(lock_info.get("run_id") or "unknown")
        pid = lock_info.get("pid")
        stage = lock_info.get("current_stage")
        stage_part = f", current stage {stage!r}" if stage else ""
        super().__init__(
            f"Pipeline run {run_id!r} (pid {pid}{stage_part}) is already active "
            f"under {study_root}"
        )


def _runtime_dir(study_root: str | Path) -> Path:
    return Path(study_root).expanduser().resolve() / RUN_RUNTIME_DIRNAME


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp"
    encoded = json.dumps(dict(payload), indent=2, sort_keys=True)
    tmp.write_text(encoded, encoding="utf-8")
    os.replace(tmp, path)


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def pid_is_alive(pid: Any) -> bool:
    """Return ``True`` when *pid* names a live OS process."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    try:
        os.kill(pid_int, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def read_active_run_lock(
    study_root: str | Path, *, cleanup_stale: bool = True
) -> dict[str, Any] | None:
    """Return active lock metadata for *study_root*, or ``None`` if unlocked.

    When ``cleanup_stale=True`` and a lock file belongs to a dead PID (or is
    corrupt), removes the stale lock file and returns ``None``.
    """
    lock_path = _runtime_dir(study_root) / RUN_LOCK_FILENAME
    if not lock_path.is_file():
        return None
    try:
        raw = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = None
    if not isinstance(raw, dict) or not pid_is_alive(raw.get("pid")):
        if cleanup_stale:
            _unlink_quietly(lock_path)
        return None
    return raw


def bump_run_marker(
    study_root: str | Path,
    *,
    run_id: str = "",
    event: str = "stage_saved",
    stage: str | None = None,
) -> dict[str, Any]:
    """Advance ``.referia-run/marker.json`` so running servers rebuild pages."""
    marker_path = _runtime_dir(study_root) / RUN_MARKER_FILENAME
    prev_seq = 0
    if marker_path.is_file():
        try:
            prev = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(prev, dict):
                prev_seq = int(prev.get("seq") or 0)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            prev_seq = 0
    payload: dict[str, Any] = {
        "seq": prev_seq + 1,
        "updated_ns": time.time_ns(),
        "run_id": str(run_id or ""),
        "event": str(event),
        "stage": stage,
    }
    _atomic_write_json(marker_path, payload)
    return payload


def read_run_marker_token(study_root: str | Path) -> tuple[int, int] | None:
    """Return ``(seq, updated_ns)`` from ``marker.json``, or ``None`` if absent."""
    marker_path = _runtime_dir(study_root) / RUN_MARKER_FILENAME
    if not marker_path.is_file():
        return None
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return (int(data.get("seq") or 0), int(data.get("updated_ns") or 0))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    try:
        st = marker_path.stat()
        return (0, int(st.st_mtime_ns))
    except OSError:
        return None


def read_run_status(study_root: str | Path) -> dict[str, Any] | None:
    """Read ``.referia-run/status.json`` if present."""
    status_path = _runtime_dir(study_root) / RUN_STATUS_FILENAME
    if not status_path.is_file():
        return None
    try:
        data = json.loads(status_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------------------
# Stopping a run (CIP-0031)
# ---------------------------------------------------------------------------


class RunNotActiveError(LookupError):
    """Raised when a stop is asked for but no matching run holds the lock."""


def _stop_summary(stop: Mapping[str, Any]) -> dict[str, Any]:
    return {"mode": stop.get("mode"), "requested_at": stop.get("requested_at")}


def read_stop_request(study_root: str | Path, run_id: str) -> dict[str, Any] | None:
    """Return the pending stop request for *run_id*, or ``None``.

    A request written for another run is ignored.
    """
    path = _runtime_dir(study_root) / RUN_STOP_FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or str(data.get("run_id")) != str(run_id):
        return None
    return data


def clear_stop_request(study_root: str | Path) -> None:
    """Remove ``.referia-run/stop.json`` if present."""
    _unlink_quietly(_runtime_dir(study_root) / RUN_STOP_FILENAME)


def request_run_stop(
    study_root: str | Path,
    *,
    run_id: str | None = None,
    mode: str = "after_batch",
    source: str = "cli",
) -> dict[str, Any]:
    """Ask the active run to stop; returns the request written to ``stop.json``.

    With no *run_id* the active lock's run is asked. Raises
    :class:`RunNotActiveError` when no run holds the lock or *run_id* does not
    match it. A pending ``now`` request is never downgraded to ``after_batch``.
    """
    if mode not in STOP_MODES:
        raise ValueError(f"stop mode must be one of {STOP_MODES}, not {mode!r}")
    active = read_active_run_lock(study_root)
    if active is None:
        raise RunNotActiveError(f"No run is active under {study_root}")
    active_id = str(active.get("run_id"))
    if run_id is not None and str(run_id) != active_id:
        raise RunNotActiveError(f"Run {run_id!r} is not the active run ({active_id!r})")
    pending = read_stop_request(study_root, active_id)
    if pending is not None and pending.get("mode") == "now":
        return pending
    request = {
        "run_id": active_id,
        "mode": mode,
        "requested_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": str(source),
        "pid": active.get("pid"),
    }
    _atomic_write_json(_runtime_dir(study_root) / RUN_STOP_FILENAME, request)
    status = read_run_status(study_root)
    if status is not None and str(status.get("run_id")) == active_id:
        _atomic_write_json(
            _runtime_dir(study_root) / RUN_STATUS_FILENAME,
            {**status, "stop_requested": _stop_summary(request)},
        )
    return request


def stop_run_now(
    study_root: str | Path,
    *,
    run_id: str | None = None,
    process: Any = None,
    source: str = "cli",
) -> bool:
    """Record a ``now`` stop and send SIGTERM to the run; ``False`` if none matches.

    *process* (a :class:`subprocess.Popen`) is terminated directly; otherwise
    the PID comes from the active lock. Never sends SIGKILL.
    """
    try:
        request = request_run_stop(study_root, run_id=run_id, mode="now", source=source)
    except RunNotActiveError:
        request = None
    if process is not None:
        if process.poll() is not None:
            return False
        process.terminate()
        return True
    if request is None or not pid_is_alive(request.get("pid")):
        return False
    import signal

    try:
        os.kill(int(request["pid"]), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stage_identifiers_for_config(
    study_root: Path, config_file: Path | None, stage_id: str | None = None
) -> set[str]:
    """Candidate stage identifiers matching *config_file* under *study_root*."""
    out: set[str] = set()
    if stage_id:
        out.add(str(stage_id))
    if config_file is None:
        return out
    try:
        cfg_res = config_file.expanduser().resolve()
    except OSError:
        return out
    if cfg_res.name not in ("_referia.yml", "_referia.md"):
        out.add(cfg_res.stem)
    else:
        out.add(cfg_res.parent.name)
        try:
            rel_parent = cfg_res.parent.relative_to(study_root.resolve())
            if str(rel_parent) != ".":
                out.add(rel_parent.as_posix())
        except ValueError:
            pass
    return out


def is_stage_unfinished_in_run(
    lock_info: Mapping[str, Any],
    *,
    study_root: str | Path,
    stage_id: str | None = None,
    config_file: Path | None = None,
) -> bool:
    """True when *lock_info* describes an active run that has not finished this stage."""
    root_res = Path(study_root).expanduser().resolve()
    finished = {str(s) for s in (lock_info.get("finished_stages") or [])}
    planned = [str(s) for s in (lock_info.get("stages") or [])]
    stage_paths = lock_info.get("stage_paths") or {}

    candidates = _stage_identifiers_for_config(root_res, config_file, stage_id)
    if config_file is not None and isinstance(stage_paths, Mapping):
        try:
            cfg_str = str(config_file.expanduser().resolve())
        except OSError:
            cfg_str = ""
        for sid, p_str in stage_paths.items():
            try:
                if cfg_str and str(Path(str(p_str)).expanduser().resolve()) == cfg_str:
                    candidates.add(str(sid))
            except OSError:
                continue

    if candidates & finished:
        return False
    if planned:
        return bool(candidates & set(planned))
    return True


class RunLockHandle:
    """Context-managed study-root lock updating ``lock.json``, ``status.json``, and ``marker.json``."""

    def __init__(
        self,
        study_root: Path,
        lock_path: Path,
        payload: dict[str, Any],
    ) -> None:
        self.study_root = study_root
        self.lock_path = lock_path
        self._payload = dict(payload)
        self._released = False

    @property
    def run_id(self) -> str:
        return str(self._payload["run_id"])

    @property
    def info(self) -> dict[str, Any]:
        return dict(self._payload)

    def mark_stage_started(
        self, stage_id: str, *, button_field: str | None = None
    ) -> None:
        self._payload["current_stage"] = str(stage_id)
        if button_field is not None:
            self._payload["current_button"] = str(button_field)
        else:
            self._payload.pop("current_button", None)
        self._payload.pop("progress", None)
        _atomic_write_json(self.lock_path, self._payload)
        self._write_status(state="running")

    def mark_progress(
        self,
        stage_id: str,
        *,
        button_field: str | None = None,
        rows_ok: int = 0,
        rows_failed: int = 0,
        rows_total: int | None = None,
    ) -> None:
        """Record rows done in the current button; written to ``status.json`` only."""
        progress: dict[str, Any] = {
            "stage": str(stage_id),
            "n_ok": int(rows_ok),
            "n_fail": int(rows_failed),
        }
        if button_field is not None:
            progress["button"] = str(button_field)
        if rows_total is not None:
            progress["n_total"] = int(rows_total)
        self._payload["progress"] = progress
        self._write_status(state="running")

    def mark_stage_saved(
        self,
        stage_id: str,
        *,
        rows_ok: int = 0,
        rows_failed: int = 0,
    ) -> dict[str, Any]:
        sid = str(stage_id)
        finished = list(self._payload.get("finished_stages") or [])
        if sid not in finished:
            finished.append(sid)
        self._payload["finished_stages"] = finished
        stage_counts = dict(self._payload.get("stage_counts") or {})
        stage_counts[sid] = {"n_ok": int(rows_ok), "n_fail": int(rows_failed)}
        self._payload["stage_counts"] = stage_counts
        if self._payload.get("current_stage") == sid:
            self._payload["current_stage"] = None
            self._payload.pop("current_button", None)
        self._payload.pop("progress", None)
        _atomic_write_json(self.lock_path, self._payload)
        marker = bump_run_marker(
            self.study_root,
            run_id=self.run_id,
            event="stage_saved",
            stage=sid,
        )
        self._write_status(state="running")
        return marker

    def _write_status(self, *, state: str, error: str | None = None) -> None:
        status_path = _runtime_dir(self.study_root) / RUN_STATUS_FILENAME
        status_payload = {
            **self._payload,
            "state": state,
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if error:
            status_payload["error"] = str(error)
        stop = read_stop_request(self.study_root, self.run_id)
        if stop is not None:
            status_payload["stop_requested"] = _stop_summary(stop)
        _atomic_write_json(status_path, status_payload)

    def release(self, *, state: str = "completed", error: str | None = None) -> None:
        if self._released:
            return
        self._released = True
        self._payload["current_stage"] = None
        self._payload.pop("current_button", None)
        self._payload.pop("progress", None)
        bump_run_marker(
            self.study_root,
            run_id=self.run_id,
            event="run_finished",
            stage=None,
        )
        clear_stop_request(self.study_root)
        self._write_status(state=state, error=error)
        try:
            if self.lock_path.is_file():
                current = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if isinstance(current, dict) and current.get("run_id") == self.run_id:
                    self.lock_path.unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError):
            _unlink_quietly(self.lock_path)

    def __enter__(self) -> RunLockHandle:
        return self

    def __exit__(self, exc_type, exc_val, _exc_tb) -> bool:
        if exc_type is not None:
            self.release(state="failed", error=str(exc_val))
        else:
            self.release(state="completed")
        return False


def acquire_run_lock(
    study_root: str | Path,
    *,
    stages: Sequence[str] = (),
    stage_paths: Mapping[str, str | Path] | None = None,
    entry_point: str = "cli",
    run_id: str | None = None,
) -> RunLockHandle:
    """Acquire an exclusive per-study-root run lock or raise ``RunAlreadyActiveError``."""
    root_res = Path(study_root).expanduser().resolve()
    rt_dir = _runtime_dir(root_res)
    rt_dir.mkdir(parents=True, exist_ok=True)
    lock_path = rt_dir / RUN_LOCK_FILENAME

    active = read_active_run_lock(root_res, cleanup_stale=True)
    if active is not None:
        raise RunAlreadyActiveError(active, root_res)

    from .run_record import new_run_id

    effective_run_id = str(run_id or new_run_id())
    resolved_stage_paths = {
        str(k): str(Path(v).expanduser().resolve())
        for k, v in (stage_paths or {}).items()
    }
    payload: dict[str, Any] = {
        "run_id": effective_run_id,
        "pid": os.getpid(),
        "entry_point": str(entry_point),
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stages": [str(s) for s in stages],
        "stage_paths": resolved_stage_paths,
        "finished_stages": [],
        "stage_counts": {},
        "current_stage": None,
    }

    for _attempt in range(2):
        try:
            fd = os.open(
                str(lock_path),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            try:
                os.write(fd, json.dumps(payload, indent=2, sort_keys=True).encode("utf-8"))
            finally:
                os.close(fd)
            clear_stop_request(root_res)
            handle = RunLockHandle(root_res, lock_path, payload)
            handle._write_status(state="running")
            return handle
        except FileExistsError:
            active = read_active_run_lock(root_res, cleanup_stale=True)
            if active is not None:
                raise RunAlreadyActiveError(active, root_res)
            continue

    active = read_active_run_lock(root_res, cleanup_stale=False) or {"run_id": "unknown"}
    raise RunAlreadyActiveError(active, root_res)
