"""Per-stage row records: ``_runs/records/<stage>.parquet`` (CIP-0030 Part 1).

Each record says how one stored value was made: the function and its version,
the fields it wrote, the arguments as the function received them (after its
defaults were applied), a hash of the prompt template, when it finished, and
whether an LLM reply was new or came from the cache.

Records are collected while a populate batch applies its outcomes, and written
only once the values they describe are saved: after each batch's flush, or with
the stage for values that flush did not cover. A stage file keeps the latest
record for each pair of index and compute; earlier values belong to snapshots.

Long text is stored as a hash. Phrases, source text and API keys are never
written.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import inspect
import json
import logging
import math
import os
import re
import time
from collections.abc import Generator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .run_record import RUNS_DIRNAME

log = logging.getLogger(__name__)

RECORDS_DIRNAME = "records"
UNKNOWN = "unknown"
MAX_SETTING_CHARS = 200
PROMPT_ARGS = ("prompt_template", "system_prompt")
RECORD_KEY = ("index", "function", "fields")

_SECRET_ARG = re.compile(r"key|secret|token|password", re.IGNORECASE)
_UNSAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9._-]")


@dataclass
class RowRecord:
    """How one row's value for one compute was made."""

    index: str
    function: str
    version: str
    fields: str
    settings: str
    prompt_hash: str
    finished: str
    reply_source: str
    model_version: str
    run_id: str = ""
    # Comma-joined names of the settings read from the data; their values
    # differ by row, so they do not count towards a settings combination.
    data_args: str = ""


_record_sink: contextvars.ContextVar[list[RowRecord] | None] = contextvars.ContextVar(
    "referia_row_record_sink", default=None
)


@contextlib.contextmanager
def collect_row_records() -> Generator[list[RowRecord], None, None]:
    """Collect a :class:`RowRecord` for every successful compute applied in the block.

    An inner collector hides its records from an outer one.
    """
    records: list[RowRecord] = []
    token = _record_sink.set(records)
    try:
        yield records
    finally:
        _record_sink.reset(token)


def collecting_row_records() -> bool:
    return _record_sink.get() is not None


def add_row_record(record: RowRecord) -> None:
    sink = _record_sink.get()
    if sink is not None:
        sink.append(record)


def _sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_missing_scalar(value: Any) -> bool:
    """Empty store cells on a scalar argument, which vongole replaces with the default."""
    if value is None:
        return True
    if isinstance(value, str):
        return value == ""
    if isinstance(value, float):
        return math.isnan(value)
    cls = type(value)
    if cls.__name__ == "NAType" and cls.__module__.startswith("pandas"):
        return True
    if cls.__module__.startswith("numpy") and getattr(value, "ndim", 1) == 0:
        try:
            return math.isnan(float(value))
        except (TypeError, ValueError):
            return False
    return False


def bound_arguments(fn: Any, kwargs: Mapping[str, Any]) -> dict[str, Any]:
    """Arguments as *fn* receives them from *kwargs*, with its defaults applied.

    A missing scalar for a parameter with a default counts as absent, as in
    vongole's admitted wrappers. Falls back to *kwargs* when *fn* has no
    inspectable signature or the arguments do not bind.
    """
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return dict(kwargs)
    params = sig.parameters
    given = {
        k: v
        for k, v in kwargs.items()
        if not (
            k in params
            and params[k].default is not inspect.Parameter.empty
            and _is_missing_scalar(v)
        )
    }
    try:
        bound = sig.bind_partial(**given)
    except TypeError:
        return dict(kwargs)
    bound.apply_defaults()
    out: dict[str, Any] = {}
    for name, value in bound.arguments.items():
        if params[name].kind is inspect.Parameter.VAR_KEYWORD and isinstance(value, Mapping):
            out.update(value)
        elif params[name].kind is not inspect.Parameter.VAR_POSITIONAL:
            out[name] = value
    return out


def _plain_scalar(value: Any) -> Any:
    if hasattr(value, "item") and callable(value.item) and getattr(value, "ndim", 1) == 0:
        try:
            return value.item()
        except (TypeError, ValueError):
            return value
    return value


def setting_value(value: Any) -> Any:
    """A short scalar as it is; anything longer or structured as a hash; ``None`` to drop."""
    value = _plain_scalar(value)
    if callable(value):
        return None
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if isinstance(value, str):
        return value if len(value) <= MAX_SETTING_CHARS else _sha256(value)
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        try:
            text = json.dumps(value, sort_keys=True, default=str)
        except (TypeError, ValueError):
            text = repr(value)
        return _sha256(text)
    return None


def _hash_value(value: Any) -> str:
    try:
        text = value if isinstance(value, str) else json.dumps(_plain_scalar(value), sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = repr(value)
    return _sha256(text)


def record_settings(arguments: Mapping[str, Any], data_args: Sequence[str] = ()) -> dict[str, Any]:
    """Settings for a record: secret-like names and unrecordable objects dropped.

    Arguments named in *data_args* were read from the row, a column or a view,
    so they are always stored as a hash, however short.
    """
    data_names = {str(n) for n in data_args}
    out: dict[str, Any] = {}
    for name, value in arguments.items():
        if _SECRET_ARG.search(str(name)):
            continue
        if callable(value):
            continue
        if str(name) in data_names:
            out[str(name)] = None if value is None else _hash_value(value)
            continue
        plain = setting_value(value)
        if plain is None and value is not None:
            continue
        out[str(name)] = plain
    return out


def prompt_hash(arguments: Mapping[str, Any]) -> str:
    parts = [str(arguments[name]) for name in PROMPT_ARGS if isinstance(arguments.get(name), str) and arguments.get(name)]
    if not parts:
        return ""
    return _sha256("\n\n".join(parts))


def reply_source(replies: Sequence[Any]) -> tuple[str, str]:
    """``(reply_source, model_version)`` from an outcome's LLM replies."""
    if not replies:
        return "none", UNKNOWN
    sources = {str(getattr(r, "reply_source", UNKNOWN)) for r in replies}
    if "new" in sources:
        source = "new"
    elif sources == {"cache"}:
        source = "cache"
    else:
        source = UNKNOWN
    version = str(getattr(replies[0], "model_version", UNKNOWN) or UNKNOWN)
    return source, version


def function_version(name: str) -> str:
    """Declared ``Spec.version`` from vongole's registry, or ``unknown``.

    ``Implementation.version`` is not used: it stays at its default when a
    component's spec is bumped. Study candidates are not in this registry;
    their version comes from the plan (``record_version``).
    """
    try:
        from vongole.registry import get_registry

        entry = get_registry().get(str(name))
        if entry is None:
            return UNKNOWN
        return str(entry.spec.version)
    except Exception:
        return UNKNOWN


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_from_plan(plan: Any, outcome: Any) -> RowRecord:
    """Build the record for one applied compute *plan* and its *outcome*.

    *plan* may carry ``record_fn`` (the registered function, whose signature
    gives the defaults), ``data_args`` (argument names read from the data) and
    ``record_version`` (the version on the function's registry entry). Without
    the last, the version is looked up in vongole's registry.
    """
    fn = getattr(plan, "record_fn", None) or plan.callable_fn
    data_args = tuple(getattr(plan, "data_args", ()) or ())
    arguments = bound_arguments(fn, plan.kwargs or {})
    source, model_version = reply_source(tuple(getattr(outcome, "llm_replies", ()) or ()))
    columns = plan.columns or []
    return RowRecord(
        index=str(plan.index),
        function=str(plan.function_name),
        version=getattr(plan, "record_version", None) or function_version(plan.function_name),
        fields=", ".join(str(c) for c in columns),
        settings=json.dumps(record_settings(arguments, data_args), sort_keys=True, default=str),
        prompt_hash=prompt_hash(arguments),
        finished=_utc_now(),
        reply_source=source,
        model_version=model_version,
        data_args=", ".join(sorted({str(n) for n in data_args})),
    )


def stage_records_path(study_root: str | Path, stage_id: str) -> Path:
    safe = _UNSAFE_ID_CHARS.sub("_", str(stage_id)).lstrip(".") or "stage"
    return (
        Path(study_root).expanduser().resolve()
        / RUNS_DIRNAME
        / RECORDS_DIRNAME
        / f"{safe}.parquet"
    )


def read_stage_records(study_root: str | Path, stage_id: str):
    """The stage's records as a DataFrame, or ``None`` when there are none."""
    import pandas as pd

    path = stage_records_path(study_root, stage_id)
    if not path.is_file():
        return None
    return pd.read_parquet(path)


def write_stage_records(
    study_root: str | Path,
    stage_id: str,
    records: Sequence[RowRecord],
    run_id: str,
) -> Path | None:
    """Upsert *records* into the stage file; a row run again replaces its record.

    Returns the path written, or ``None`` when there was nothing to write or
    the write failed (logged, never raised).
    """
    if not records:
        return None
    import pandas as pd

    path = stage_records_path(study_root, stage_id)
    from referia.assess.variants import SharedStoreError, assert_writable_store, find_variant_root

    variant_root = find_variant_root(study_root)
    if variant_root is not None:
        try:
            assert_writable_store(path, variant_root)
        except SharedStoreError as exc:
            log.warning("Not writing row records: %s", exc)
            return None
    rows = [{**asdict(r), "run_id": str(run_id)} for r in records]
    new = pd.DataFrame(rows, columns=pd.Index(list(RowRecord.__dataclass_fields__)))
    new = new.drop_duplicates(subset=list(RECORD_KEY), keep="last")
    try:
        if path.is_file():
            old = pd.read_parquet(path)
            keys = set(map(tuple, new[list(RECORD_KEY)].astype(str).values.tolist()))
            keep = [
                tuple(row) not in keys
                for row in old[list(RECORD_KEY)].astype(str).values.tolist()
            ]
            new = pd.concat([old[keep], new], ignore_index=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp"
        new.to_parquet(tmp, index=False)
        os.replace(tmp, path)
    except Exception as exc:
        log.warning("Could not write row records %s: %s", path, exc)
        return None
    return path
