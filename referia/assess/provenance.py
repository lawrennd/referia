"""Where a stored value came from: ``referia provenance`` (CIP-0030 Part 1).

Reads a stage's row records (``_runs/records/<stage>.parquet``) and its
output stores, then reports, for each field, how many rows were made with
each combination of settings. Rows with a value but no record were made
before records existed and are reported as ``unknown``; their settings are
never guessed from the stage's current parameters.

A combination is the function, its version, the model version, the prompt
hash and the recorded settings. Settings read from the row (``data_args``)
differ by row and are left out.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Any

from .row_records import UNKNOWN, _is_missing_scalar, read_stage_records, stage_records_path
from .run_record import run_launchers, stage_run_dates

COMBINATION_KEYS = ("function", "version", "model_version", "prompt_hash")


class ProvenanceError(Exception):
    """The stage could not be found or read."""


@dataclass
class SettingsGroup:
    """Rows of one field made with one combination of settings."""

    function: str
    version: str
    model_version: str
    prompt_hash: str
    settings: dict[str, Any]
    rows: int = 0
    first: str = ""
    last: str = ""
    run_ids: set[str] = dc_field(default_factory=set)
    # Who launched the runs that made these rows; ``None`` until looked up.
    # Not part of the combination: the same settings give the same group.
    launched_by: list[str] | None = None

    def label(self) -> str:
        parts = [self.function]
        if self.version and self.version != UNKNOWN:
            parts[0] += f" {self.version}"
        if self.model_version and self.model_version != UNKNOWN:
            parts.append(self.model_version)
        parts.extend(f"{k} {_short(v)}" for k, v in sorted(self.settings.items()))
        if self.prompt_hash:
            parts.append(f"prompt {_short(self.prompt_hash)}")
        first, last = self.first[:10], self.last[:10]
        if first:
            parts.append(first if first == last else f"{first} to {last}")
        if self.launched_by is not None:
            parts.append("launched by " + " and ".join(self.launched_by))
        return ", ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "function": self.function,
            "version": self.version,
            "model_version": self.model_version,
            "prompt_hash": self.prompt_hash,
            "settings": self.settings,
            "rows": self.rows,
            "first": self.first,
            "last": self.last,
            "launched_by": self.launched_by,
        }


@dataclass
class FieldProvenance:
    """How the stored values of one field were made."""

    field: str
    groups: list[SettingsGroup] = dc_field(default_factory=list)
    # Rows with a value and no record; ``None`` when no store was read.
    unknown: int | None = None

    @property
    def rows(self) -> int:
        return sum(g.rows for g in self.groups) + (self.unknown or 0)

    @property
    def n_combinations(self) -> int:
        return len(self.groups) + (1 if self.unknown else 0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "rows": self.rows,
            "unknown": self.unknown,
            "groups": [g.to_dict() for g in self.groups],
        }


def _short(value: Any) -> str:
    text = str(value)
    if text.startswith("sha256:"):
        return text[:15]
    return text


def _split_names(text: Any) -> list[str]:
    if not isinstance(text, str):
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _load_settings(text: Any) -> dict[str, Any]:
    if not isinstance(text, str) or not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _str_or_empty(value: Any) -> str:
    return "" if _is_missing_scalar(value) else str(value)


def _combination_settings(records) -> list[dict[str, Any]]:
    """Each record's settings without the arguments read from the data.

    Records written before ``data_args`` was recorded do not name them; for
    those, a setting whose value changes between rows of one function in one
    run is taken to be data.
    """
    settings = [_load_settings(s) for s in records["settings"]]
    if "data_args" in records.columns:
        names: list[set[str] | None] = [None if _is_missing_scalar(v) else set(_split_names(v)) for v in records["data_args"]]
    else:
        names = [None] * len(settings)

    groups: dict[tuple[str, str], list[int]] = {}
    for i, (fn, rid) in enumerate(zip(records["function"], records["run_id"])):
        if names[i] is None:
            groups.setdefault((str(fn), _str_or_empty(rid)), []).append(i)
    for members in groups.values():
        varying: set[str] = set()
        keys = set().union(*(settings[i].keys() for i in members))
        for key in keys:
            values = {json.dumps(settings[i].get(key), sort_keys=True, default=str) for i in members}
            if len(values) > 1:
                varying.add(key)
        for i in members:
            names[i] = varying

    return [{k: v for k, v in s.items() if k not in (n or ())} for s, n in zip(settings, names)]


def _records_for_field(records, field: str):
    mask = [field in _split_names(f) for f in records["fields"]]
    return records[mask]


def _group_records(records) -> list[SettingsGroup]:
    groups: dict[str, SettingsGroup] = {}
    for (_, row), settings in zip(records.iterrows(), _combination_settings(records)):
        parts: dict[str, Any] = {k: _str_or_empty(row.get(k)) for k in COMBINATION_KEYS}
        key = json.dumps([parts, settings], sort_keys=True, default=str)
        group = groups.get(key)
        if group is None:
            group = groups[key] = SettingsGroup(settings=settings, **parts)
        group.rows += 1
        group.run_ids.add(_str_or_empty(row.get("run_id")))
        finished = _str_or_empty(row.get("finished"))
        if finished:
            group.first = min(group.first or finished, finished)
            group.last = max(group.last, finished)
    return sorted(groups.values(), key=lambda g: (-g.rows, g.first))


def _filled_indices(store, field: str) -> set[str] | None:
    if store is None or field not in store.columns:
        return None
    filled = set()
    for index, value in zip(store.index, store[field]):
        if not _is_missing_scalar(value):
            filled.add(str(index))
    return filled


def field_provenance(records, field: str, store=None) -> FieldProvenance:
    """Settings groups for *field*, and rows of *store* with a value but no record.

    *records* is a stage's records frame or ``None``; *store* a frame indexed
    like the records (``str(index)``), or ``None`` to skip the unknown count.
    """
    result = FieldProvenance(field=field)
    recorded: set[str] = set()
    if records is not None and len(records):
        mine = _records_for_field(records, field)
        if len(mine):
            result.groups = _group_records(mine)
            recorded = {str(i) for i in mine["index"]}
    filled = _filled_indices(store, field)
    if filled is not None:
        result.unknown = len(filled - recorded)
    return result


def recorded_fields(records) -> list[str]:
    if records is None:
        return []
    fields: set[str] = set()
    for text in records["fields"]:
        fields.update(_split_names(text))
    return sorted(fields)


def mixed_settings(records, data=None) -> dict[str, int]:
    """Fields whose values were made with more than one combination of settings.

    With *data* (the stage's frame), rows with a value but no record count as
    one more combination.
    """
    if records is None or not len(records):
        return {}
    out: dict[str, int] = {}
    for name in recorded_fields(records):
        n = field_provenance(records, name, data).n_combinations
        if n > 1:
            out[name] = n
    return out


MIXED_SETTINGS_LABEL = (
    "Columns filled with more than one combination of settings; see referia provenance"
)


def mixed_settings_status(config_file: str | Path, data=None) -> dict[str, Any] | None:
    """The ``mixed_settings`` store status entry for a stage's config, or ``None``.

    *data* is the stage's pandas frame or lynguine ``CustomDataFrame``.
    """
    import pandas as pd

    records = find_stage_records(config_file)
    if records is None:
        return None
    frame = None
    if isinstance(data, pd.DataFrame):
        frame = data
    elif data is not None and hasattr(data, "to_pandas"):
        present = set(map(str, data.columns))
        cols = [c for c in recorded_fields(records) if c in present]
        frame = data.to_pandas()[cols] if cols else None
    columns = mixed_settings(records, frame)
    if not columns:
        return None
    return {"label": MIXED_SETTINGS_LABEL, "columns": columns}


def find_stage_records(config_file: str | Path):
    """Records for the stage configured by *config_file*, or ``None``.

    Looks in the config's own directory first, then each parent, with the
    stage id taken relative to that directory (``reviews/embed.md`` from a
    parent is ``reviews/embed``).
    """
    path = Path(config_file).expanduser().resolve()
    for root in path.parents:
        stage_id = path.relative_to(root).with_suffix("").as_posix()
        if stage_records_path(root, stage_id).is_file():
            return read_stage_records(root, stage_id)
    return None


def _load_stage_meta(study_root: Path, stage_id: str) -> tuple[Path, dict[str, Any]]:
    import frontmatter

    path = study_root / f"{stage_id}.md"
    if not path.is_file():
        raise ProvenanceError(f"no stage {stage_id!r}: {path} does not exist")
    try:
        meta = dict(frontmatter.load(path))
    except Exception as exc:
        raise ProvenanceError(f"could not read {path}: {exc}") from exc
    if meta.get("layout") != "referia":
        raise ProvenanceError(f"{path} is not a referia stage (layout is not 'referia')")
    return path, meta


def _iter_write_blocks(meta: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    from .compute.pipeline import WRITE_STORE_ROLES, _store_path_key

    for role in sorted(WRITE_STORE_ROLES):
        raw = meta.get(role)
        for block in raw if isinstance(raw, list) else [raw]:
            if _store_path_key(block):
                yield block


def read_output_stores(stage_path: Path, meta: Mapping[str, Any]) -> list:
    """The stage's output stores that exist on disk, each indexed by its ``index`` column."""
    from .compute.pipeline import _store_path_key
    from .stage_checks import read_check_store

    frames = []
    for block in _iter_write_blocks(meta):
        # _iter_write_blocks yields only blocks that have a path.
        path = stage_path.parent / os.path.expandvars(str(_store_path_key(block)))
        try:
            df = read_check_store(path)
        except (FileNotFoundError, ValueError):
            continue
        index = block.get("index")
        if isinstance(index, str) and index in df.columns:
            df = df.set_index(index)
        df.index = df.index.map(str)
        frames.append(df)
    return frames


def _add_launchers(study_root: Path, results: list[FieldProvenance]) -> None:
    """Name who launched the runs behind each group; ``unknown`` where a run does not say."""
    groups = [g for r in results for g in r.groups]
    launchers = run_launchers(study_root, set().union(*(g.run_ids for g in groups)))
    for group in groups:
        names = {launchers.get(rid, UNKNOWN) for rid in group.run_ids}
        # Known names first, then unknown.
        group.launched_by = sorted(names, key=lambda n: (n == UNKNOWN, n))


def stage_provenance(
    study_root: str | Path, stage_id: str, fields: Iterable[str] | None = None
) -> list[FieldProvenance]:
    """Provenance of each field of *stage_id*.

    By default: every recorded field and every column the stage declares in
    its output ``columns`` (all stored columns when it declares none).
    """
    root = Path(study_root).expanduser().resolve()
    stage_path, meta = _load_stage_meta(root, stage_id)
    records = read_stage_records(root, stage_id)
    stores = read_output_stores(stage_path, meta)

    if fields is None:
        names: set[str] = set()
        if records is not None:
            for text in records["fields"]:
                names.update(_split_names(text))
        declared = [
            str(c)
            for block in _iter_write_blocks(meta)
            for c in (block.get("columns") or [])
        ]
        if declared:
            names.update(declared)
        else:
            for df in stores:
                names.update(str(c) for c in df.columns)
        fields = sorted(names)

    out = []
    for name in fields:
        store = next((df for df in stores if name in df.columns), None)
        out.append(field_provenance(records, name, store))
    _add_launchers(root, out)
    return out


def index_records(
    study_root: str | Path, stage_id: str, index: str, field: str | None = None
) -> list[dict[str, Any]]:
    """The latest record of each compute that wrote row *index* (optionally only *field*)."""
    root = Path(study_root).expanduser().resolve()
    _load_stage_meta(root, stage_id)
    records = read_stage_records(root, stage_id)
    if records is None:
        return []
    mine = records[records["index"].astype(str) == str(index)]
    if field is not None:
        mine = _records_for_field(mine, field)
    run_ids = [_str_or_empty(r) for r in mine["run_id"]]
    launchers = run_launchers(root, run_ids)
    run_dates = stage_run_dates(root, stage_id, run_ids)
    out = []
    for _, row in mine.iterrows():
        entry: dict[str, Any] = {str(k): _str_or_empty(v) for k, v in row.items()}
        entry["launched_by"] = launchers.get(entry.get("run_id", ""), UNKNOWN)
        entry["run_date"] = run_dates.get(entry.get("run_id", ""))
        entry["settings"] = _load_settings(row.get("settings"))
        out.append(entry)
    return out


def format_provenance(results: Iterable[FieldProvenance]) -> str:
    lines = []
    for result in results:
        lines.append(f"{result.field}: {result.rows:,} rows")
        width = max([len(f"{g.rows:,}") for g in result.groups] + [len(f"{result.unknown or 0:,}")])
        if result.unknown:
            lines.append(f"  {result.unknown:>{width},}  unknown (made before run records)")
        for group in result.groups:
            lines.append(f"  {group.rows:>{width},}  {group.label()}")
        if result.unknown is None and result.groups:
            lines.append("  (no output store holds this field, so rows without records are not counted)")
    return "\n".join(lines)


def format_index_records(index: str, records: list[dict[str, Any]]) -> str:
    if not records:
        return f"{index}: no records (made before run records, or never computed)"
    lines = []
    for rec in records:
        lines.append(f"{index} / {rec.get('fields', '')}:")
        for key in ("function", "version", "model_version", "reply_source", "prompt_hash", "finished", "run_id", "launched_by"):
            lines.append(f"  {key}: {rec.get(key, '') or UNKNOWN}")
        lines.append(f"  run_date: {rec.get('run_date') or 'not recorded'}")
        for key, value in sorted(rec.get("settings", {}).items()):
            lines.append(f"  settings.{key}: {_short(value)}")
    return "\n".join(lines)
