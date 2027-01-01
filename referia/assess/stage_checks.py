"""Checks between stages (CIP-0030 Part 3).

A stage may declare a top-level ``checks`` list. Each check measures one of
the stage's saved stores and compares the measure with limits::

    checks:
      - name: benefit phrases
        store: _data/corpus/phrases.parquet
        where: {kind: benefit}
        measure: rows
        expect: 7815
        tolerance: 0.2
        on_fail: stop
        source: "phrase counts from the 2025 corpus"

Checks run after the stage saves and before the next stage opens. A failed
``stop`` check keeps the stage's output and ends the run. ``max_change``
compares with the same check in the last accepted run of the same variant.

A count that follows from the study's choices (CIP-0023) is taken from there
instead of being written in the check::

        expect_from: {choices: _data/10_multiverse/choices.yml, product: fingerprint}

``per: branch`` gives the results in one branch, and ``count: branches`` in
place of ``product`` gives the number of branches.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from referia.assess.run_record import iter_run_summaries, run_started_key

__all__ = [
    "CHECK_MEASURES",
    "CheckSpecError",
    "StageCheck",
    "evaluate_check",
    "expected_count",
    "latest_accepted_value",
    "latest_stage_checks",
    "parse_checks",
    "parse_accept",
    "read_check_store",
]

CHECK_MEASURES = ("rows", "missing", "distinct", "min", "max", "value", "items")
_COLUMN_MEASURES = {"missing", "distinct", "min", "max", "value", "items"}
_ON_FAIL = ("warn", "stop")
_LIMIT_KEYS = ("expect", "min", "max", "max_change")
_EXPECT_FROM_KEYS = {"choices", "product", "count", "per"}
_KNOWN_KEYS = {
    "expect_from",
    "name", "store", "where", "measure", "column", "tolerance", "on_fail", "source",
    *_LIMIT_KEYS,
}


class CheckSpecError(ValueError):
    """A ``checks`` entry that cannot be run as written."""


@dataclass
class StageCheck:
    name: str
    store: str
    measure: str
    column: str | None = None
    where: dict[str, Any] = dc_field(default_factory=dict)
    expect: float | None = None
    expect_from: dict[str, str] | None = None
    tolerance: float | None = None
    min: float | None = None
    max: float | None = None
    max_change: float | None = None
    on_fail: str = "warn"
    source: str | None = None


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CheckSpecError(f"{what} must be a number, got {value!r}")
    return float(value)


def _parse_expect_from(raw: Any, where_at: str) -> dict[str, str]:
    what = f"{where_at}: expect_from"
    if not isinstance(raw, Mapping):
        raise CheckSpecError(f"{what} must name the choices file and a product")
    unknown = sorted(set(map(str, raw)) - _EXPECT_FROM_KEYS)
    if unknown:
        raise CheckSpecError(f"{what} has unknown key(s): {', '.join(unknown)}")
    for key, value in raw.items():
        if not isinstance(value, str) or not value.strip():
            raise CheckSpecError(f"{what}: {key} must be text")
    if "choices" not in raw:
        raise CheckSpecError(f"{what} needs choices, the path of the choices file")
    if ("product" in raw) == ("count" in raw):
        raise CheckSpecError(f"{what} needs either product, or count: branches")
    if raw.get("count", "branches") != "branches":
        raise CheckSpecError(f"{what}: count must be branches, got {raw['count']!r}")
    if "per" in raw and ("count" in raw or raw["per"] != "branch"):
        raise CheckSpecError(f"{what}: per must be branch, and needs a product")
    return {str(k): v.strip() for k, v in raw.items()}


def parse_checks(raw: Any) -> list[StageCheck]:
    """Validate a stage's ``checks`` list; raise :class:`CheckSpecError` on the first problem."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise CheckSpecError("checks must be a list")
    checks: list[StageCheck] = []
    seen: set[str] = set()
    for i, entry in enumerate(raw):
        where_at = f"checks[{i}]"
        if not isinstance(entry, Mapping):
            raise CheckSpecError(f"{where_at} must be a mapping")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise CheckSpecError(f"{where_at} needs a name")
        name = name.strip()
        where_at = f"check {name!r}"
        if name in seen:
            raise CheckSpecError(f"two checks are named {name!r}")
        seen.add(name)
        unknown = sorted(set(map(str, entry)) - _KNOWN_KEYS)
        if unknown:
            raise CheckSpecError(f"{where_at} has unknown key(s): {', '.join(unknown)}")
        store = entry.get("store")
        if not isinstance(store, str) or not store.strip():
            raise CheckSpecError(f"{where_at} needs a store")
        measure = entry.get("measure")
        if measure not in CHECK_MEASURES:
            raise CheckSpecError(
                f"{where_at} has unknown measure {measure!r}; "
                f"use one of {', '.join(CHECK_MEASURES)}"
            )
        column = entry.get("column")
        if measure in _COLUMN_MEASURES:
            if not isinstance(column, str) or not column:
                raise CheckSpecError(f"{where_at}: measure {measure!r} needs a column")
        elif column is not None:
            raise CheckSpecError(f"{where_at}: measure 'rows' takes no column")
        where = entry.get("where") or {}
        if not isinstance(where, Mapping):
            raise CheckSpecError(f"{where_at}: where must be a mapping of column to value")
        limits = {k: _number(entry[k], f"{where_at}: {k}") for k in _LIMIT_KEYS if entry.get(k) is not None}
        expect_from = None
        if entry.get("expect_from") is not None:
            if "expect" in limits:
                raise CheckSpecError(f"{where_at} has both expect and expect_from; use one")
            expect_from = _parse_expect_from(entry["expect_from"], where_at)
        if not limits and expect_from is None:
            raise CheckSpecError(
                f"{where_at} needs at least one of {', '.join(_LIMIT_KEYS)} or expect_from"
            )
        tolerance = None
        if entry.get("tolerance") is not None:
            if "expect" not in limits:
                raise CheckSpecError(f"{where_at}: tolerance needs expect")
            tolerance = _number(entry["tolerance"], f"{where_at}: tolerance")
            if tolerance < 0:
                raise CheckSpecError(f"{where_at}: tolerance must not be negative")
        if limits.get("max_change", 0) < 0:
            raise CheckSpecError(f"{where_at}: max_change must not be negative")
        on_fail = entry.get("on_fail", "warn")
        if on_fail not in _ON_FAIL:
            raise CheckSpecError(f"{where_at}: on_fail must be warn or stop, got {on_fail!r}")
        source = entry.get("source")
        checks.append(
            StageCheck(
                name=name,
                store=store.strip(),
                measure=str(measure),
                column=column,
                where={str(k): v for k, v in where.items()},
                expect=limits.get("expect"),
                expect_from=expect_from,
                tolerance=tolerance,
                min=limits.get("min"),
                max=limits.get("max"),
                max_change=limits.get("max_change"),
                on_fail=str(on_fail),
                source=None if source is None else str(source),
            )
        )
    return checks


def parse_accept(values: Sequence[str] | None) -> dict[str, str]:
    """Turn ``--accept "NAME: reason"`` values into ``{name: reason}``."""
    out: dict[str, str] = {}
    for raw in values or ():
        name, sep, reason = str(raw).partition(":")
        name, reason = name.strip(), reason.strip()
        if not sep or not name or not reason:
            raise ValueError(f'--accept needs "NAME: reason", got {raw!r}')
        out[name] = reason
    return out


def store_path(stage_dir: str | Path, store: str) -> Path:
    return Path(stage_dir) / os.path.expandvars(store)


def expected_count(check: StageCheck, stage_dir: str | Path) -> float | None:
    """The number *check* expects: as written, or counted from the study's choices.

    In a variant the choices are the primary study's, as its variants file is.
    Raises ``ValueError`` when they cannot be read or lack the product.
    """
    if check.expect_from is None:
        return check.expect
    from referia.assess.choices import load_choices, multiverse_grid
    from referia.assess.variants import find_variant_root

    folder = find_variant_root(stage_dir)
    root = Path(stage_dir) if folder is None else folder.parent.parent
    path = os.path.expandvars(check.expect_from["choices"])
    choices = load_choices(root, path)
    if choices is None:
        raise ValueError(f"{path} does not exist")
    grid = multiverse_grid(choices)
    if "count" in check.expect_from:
        return float(len(grid["branches"]))
    size = grid["products"].get(check.expect_from["product"])
    if size is None:
        raise ValueError(
            f"{path} has no product {check.expect_from['product']!r}; "
            f"it has {', '.join(grid['products'])}"
        )
    return float((size["per_branch"] if "per" in check.expect_from else size)["results"])


def read_check_store(path: str | Path):
    """Read a saved store as a DataFrame using lynguine's reader for its extension."""
    from lynguine.access.io import read_auto

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"store {p} does not exist")
    if p.is_dir():
        raise ValueError(f"store {p} is a directory; checks read single-file stores")
    df = read_auto({"filename": str(p)})
    if df is None:
        raise ValueError(f"store {p} has a file type checks cannot read")
    return df


def check_columns(check: StageCheck) -> list[str]:
    cols = list(check.where)
    if check.column:
        cols.append(check.column)
    return cols


def _select(df, check: StageCheck):
    missing = [c for c in check_columns(check) if c not in df.columns]
    if missing:
        raise KeyError(f"column(s) not in store: {', '.join(missing)}")
    for col, want in check.where.items():
        if isinstance(want, (list, tuple, set)):
            df = df[df[col].isin(list(want))]
        else:
            df = df[df[col] == want]
    return df


def _scalar(value: Any) -> Any:
    if hasattr(value, "item") and callable(value.item):
        return value.item()
    return value


def _item_count(value: Any, column: str | None) -> int:
    """Number of items in one list cell; an empty cell counts as none."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0
    if isinstance(value, (str, bytes, Mapping)) or not hasattr(value, "__len__"):
        raise ValueError(f"measure 'items' needs lists in {column!r}, found {type(value).__name__}")
    return len(value)


def measure_value(df, check: StageCheck) -> Any:
    rows = _select(df, check)
    if check.measure == "rows":
        return int(len(rows))
    col = rows[check.column]
    if check.measure == "missing":
        return int(col.isna().sum())
    if check.measure == "distinct":
        return int(col.nunique(dropna=True))
    if check.measure == "value":
        if len(rows) != 1:
            raise ValueError(f"measure 'value' needs exactly one row, found {len(rows)}")
        return _scalar(col.iloc[0])
    if check.measure == "items":
        return sum(_item_count(v, check.column) for v in col)
    present = col.dropna()
    if present.empty:
        return None
    return _scalar(present.min() if check.measure == "min" else present.max())


def _relative_change(value: float, previous: float) -> float:
    if previous == 0:
        return 0.0 if value == 0 else math.inf
    return abs(value - previous) / abs(previous)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)) and not (isinstance(value, float) and math.isnan(value)):
        return float(value)
    return None


def evaluate_check(
    check: StageCheck,
    stage_dir: str | Path,
    *,
    previous: Any = None,
    accept_reason: str | None = None,
) -> dict[str, Any]:
    """Measure *check* and compare it with its limits; return the run.yml entry."""
    result: dict[str, Any] = {
        "name": check.name,
        "store": check.store,
        "measure": check.measure,
        "on_fail": check.on_fail,
        "value": None,
        "passed": False,
        "problems": [],
    }
    if check.column:
        result["column"] = check.column
    if check.source:
        result["source"] = check.source
    try:
        value = measure_value(read_check_store(store_path(stage_dir, check.store)), check)
    except Exception as exc:
        result["problems"].append(f"could not measure: {exc}")
        value = None
    else:
        result["value"] = value
        num = _as_float(value)
        try:
            expect = expected_count(check, stage_dir)
        except ValueError as exc:
            expect = None
            result["problems"].append(f"could not work out what to expect: {exc}")
        if check.expect_from is not None:
            result["expect_from"] = dict(check.expect_from)
        if expect is not None:
            result["expect"] = expect
            if num is None:
                result["problems"].append(f"value {value!r} is not a number")
            elif check.tolerance is not None:
                result["tolerance"] = check.tolerance
                if abs(num - expect) > check.tolerance * abs(expect):
                    result["problems"].append(
                        f"{value} is outside {expect:g} ± {check.tolerance:g}"
                    )
            elif num != expect:
                result["problems"].append(f"{value} is not {expect:g}")
        if check.min is not None:
            result["min"] = check.min
            if num is None or num < check.min:
                result["problems"].append(f"{value} is below {check.min:g}")
        if check.max is not None:
            result["max"] = check.max
            if num is None or num > check.max:
                result["problems"].append(f"{value} is above {check.max:g}")
        if check.max_change is not None:
            result["max_change"] = check.max_change
            prev = _as_float(previous)
            if prev is None:
                result["note"] = "no accepted run to compare with"
            else:
                result["previous"] = previous
                if num is None:
                    result["problems"].append(f"value {value!r} is not a number")
                else:
                    change = _relative_change(num, prev)
                    if change > check.max_change:
                        result["problems"].append(
                            f"{value} changed by {change:.0%} from {previous} "
                            f"(more than {check.max_change:.0%})"
                        )
    result["passed"] = not result["problems"]
    if not result["passed"] and accept_reason:
        result["accepted"] = accept_reason
    return result


def _stage_check_entry(data: Mapping[str, Any], stage_id: str, name: str) -> dict | None:
    for stage in data.get("stages") or []:
        if not isinstance(stage, Mapping) or stage.get("id") != stage_id:
            continue
        for entry in stage.get("checks") or []:
            if isinstance(entry, Mapping) and entry.get("name") == name:
                return dict(entry)
    return None


def latest_accepted_value(
    study_root: str | Path,
    stage_id: str,
    name: str,
    *,
    variant: Any = None,
    exclude_run: str | None = None,
) -> Any:
    """The check's value in the most recent accepted run of the same variant, or ``None``."""
    best: tuple[tuple[str, int, str], Any] | None = None
    for data in iter_run_summaries(study_root):
        if data.get("accepted") is not True or data.get("variant") != variant:
            continue
        if exclude_run is not None and data.get("run_id") == exclude_run:
            continue
        entry = _stage_check_entry(data, stage_id, name)
        if entry is None or entry.get("value") is None:
            continue
        key = run_started_key(data)
        if best is None or key > best[0]:
            best = (key, entry["value"])
    return None if best is None else best[1]


def latest_stage_checks(study_root: str | Path, stage_id: str) -> dict[str, Any] | None:
    """Check results for *stage_id* from the most recent run that checked it."""
    best: tuple[tuple[str, int, str], dict[str, Any]] | None = None
    for data in iter_run_summaries(study_root):
        for stage in data.get("stages") or []:
            if not isinstance(stage, Mapping) or stage.get("id") != stage_id:
                continue
            checks = stage.get("checks")
            if not isinstance(checks, list) or not checks:
                continue
            key = run_started_key(data)
            if best is None or key > best[0]:
                best = (key, {
                    "run_id": data.get("run_id"),
                    "started_at": data.get("started_at"),
                    "accepted": data.get("accepted"),
                    "checks": [dict(c) for c in checks if isinstance(c, Mapping)],
                })
    return None if best is None else best[1]
