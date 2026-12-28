"""Warnings for computes that are in the wrong place (CIP-0044).

A compute looks the same wherever it is in a configuration, but its place decides when
it runs and whether it replaces a value that is already there. The place should follow
from who owns the value:

- the source data: ``input:``
- the reviewer, who starts from a suggestion: ``type: precompute``
- the reviewer, who asks for it: a button
- the program, which keeps it up to date: top-level ``compute:``

Nothing here changes how a configuration runs.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from functools import lru_cache
from typing import Any

# Stores that are read as source data, in both config dialects.
INPUT_STORES = (
    "input",
    "allocation",
    "additional",
    "data",
    "constants",
    "global_consts",
)
# Stores that referia saves.
SAVED_STORES = (
    "output",
    "scores",
    "writedata",
    "writeseries",
    "series",
    "parameters",
    "globals",
    "cache",
    "global_cache",
    "parameter_cache",
    "series_cache",
)
# Review entries that show a value and do not let the reviewer edit it.
_DISPLAY_TYPES = frozenset(
    {
        "HTML",
        "HTMLMath",
        "Label",
        "Markdown",
        "PlotlyFigure",
        "PopulateButton",
        "ReloadButton",
        "RunButton",
        "SaveButton",
    }
)
# Keys that hold more review entries.
_NESTED_REVIEW_KEYS = ("entries", "children", "specifications")


@lru_cache(maxsize=8)
def profile_effects(profile: str = "restricted") -> dict[str, str | None]:
    """Return each function that *profile* has, with its declared effect.

    The import is here because loading the compute engine is slow, and a
    configuration without computes does not need it.
    """
    from referia.assess.compute import Compute

    return engine_effects(Compute({"compute_profile": profile}))


@lru_cache(maxsize=1)
def input_effects() -> dict[str, str | None]:
    """Return the functions an ``input:`` has when it sets no ``compute_profile``."""
    from lynguine.assess.compute import Compute

    return engine_effects(Compute({}))


def engine_effects(engine: Any) -> dict[str, str | None]:
    """Return ``{function name: effect}`` for a compute engine."""
    return {
        entry["name"]: entry.get("effect") for entry in engine._compute_functions_list()
    }


def _entries(value: Any) -> list[Mapping]:
    """Return the compute entries in *value*, which may be one entry or a list."""
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, Mapping)]


def _get(data: Any, key: str) -> Any:
    """Return ``data[key]`` or None, for a mapping or an ``Interface``."""
    return data[key] if key in data else None


def _store_specs(store: Any) -> Iterator[Mapping]:
    """Yield *store* and every specification nested in it."""
    for spec in _entries(store):
        yield spec
        if "specifications" in spec:
            yield from _store_specs(spec["specifications"])


def _review_entries(review: Any) -> Iterator[Mapping]:
    """Yield every review entry, including those inside groups and sections."""
    for entry in _entries(review):
        yield entry
        if entry.get("type") in ("precompute", "postcompute"):
            continue
        for key in _NESTED_REVIEW_KEYS:
            if key in entry:
                yield from _review_entries(entry[key])


def _button_computes(item: Mapping) -> list[Mapping]:
    """Return a review entry's own computes, which a button keeps in ``args:``."""
    args = item.get("args")
    nested = args.get("compute") if isinstance(args, Mapping) else None
    return [*_entries(item.get("compute")), *_entries(nested)]


def _fields(entry: Mapping) -> list[str]:
    field = entry.get("field")
    fields = field if isinstance(field, list) else [field]
    return [str(name) for name in fields if name not in (None, "", "_")]


def _describe(place: str, entry: Mapping) -> str:
    """Name an entry by its place, function and first fields."""
    fields = _fields(entry)
    text = f"{place}: {entry.get('function') or 'entry with no function'}"
    if fields:
        shown = ", ".join(fields[:3]) + (", ..." if len(fields) > 3 else "")
        text += f" for {shown}"
    return text


def _uses_memo(entry: Mapping) -> bool:
    memo = entry.get("memo")
    return memo is True or (
        isinstance(memo, str) and memo.strip().lower() == "inputs"
    )


def _function_warning(
    label: str, entry: Mapping, functions: Mapping[str, str | None], profile: str
) -> list[str]:
    name = entry.get("function")
    if not name:
        return [f"{label} names no function, so it cannot run"]
    if name in functions:
        return []
    return [
        f"{label} uses a function that is not available here with "
        f"compute_profile {profile!r}. Check its name, whether it needs an optional "
        f"package, and whether it comes from --candidate-path"
    ]


def _input_warnings(
    data: Any,
    functions: Mapping[str, str | None],
    inputs: Mapping[str, str | None],
    profile: str,
) -> Iterator[str]:
    for key in INPUT_STORES:
        for spec in _store_specs(_get(data, key)):
            own_profile = spec.get("compute_profile")
            for entry in _entries(spec.get("compute")):
                label = _describe(f"{key} compute", entry)
                name = entry.get("function")
                if own_profile is None and name in functions and name not in inputs:
                    yield (
                        f"{label} uses a function that an input does not have unless "
                        f"it sets compute_profile"
                    )
                else:
                    yield from _function_warning(
                        label, entry, functions, str(own_profile or profile)
                    )
                ignored = [k for k in ("refresh", "memo") if k in entry]
                if ignored:
                    yield (
                        f"{label} sets {' and '.join(ignored)}, which an input "
                        f"ignores. It is worked out again at every load"
                    )


def _saved_warnings(data: Any) -> Iterator[str]:
    for key in SAVED_STORES:
        for spec in _store_specs(_get(data, key)):
            for entry in _entries(spec.get("compute")):
                yield (
                    f"{_describe(f'{key} compute', entry)} replaces saved values at "
                    f"every load, including any typed by hand. Use type: precompute to "
                    f"suggest a value, or the top-level compute: to keep it up to date"
                )


def _precompute_warnings(
    entry: Mapping,
    functions: Mapping[str, str | None],
    inputs: Mapping[str, str | None],
    profile: str,
) -> Iterator[str]:
    label = _describe("precompute", entry)
    name = str(entry.get("function") or "")
    if name == "named_store_status":
        yield (
            f"{label} gives an empty result, because it is not told which stage it is in. "
            f"Use store_status: true instead. The field then needs no place in columns:, "
            f"but leave it there if the saved file has it and strict_columns is on"
        )
        return
    yield from _function_warning(label, entry, functions, profile)
    if entry.get("refresh"):
        yield (
            f"{label} sets refresh: true, so it runs again whenever a record is opened. "
            f"Use a button for slow work, or the top-level compute: with memo: inputs "
            f"to keep a value up to date"
        )
    if _uses_memo(entry):
        yield (
            f"{label} sets memo, which can replace a value typed by hand. Use the "
            f"top-level compute: to keep a value up to date"
        )
    if "column_args" in entry:
        yield (
            f"{label} reads other records through column_args. Use a button, or a "
            f"later stage"
        )
    if name in functions:
        effect = functions[name]
        if effect == "external":
            yield (
                f"{label} calls an outside service whenever a record with a blank is "
                f"opened. Use a button"
            )
        elif effect is None and name not in inputs:
            yield f"{label} uses a function that does not declare its effect"


def _top_level_warnings(
    data: Any,
    functions: Mapping[str, str | None],
    profile: str,
    edited: set[str],
) -> Iterator[str]:
    for phase in ("precompute", "postcompute"):
        if _entries(_get(data, phase)):
            yield (
                f"top-level {phase}: is ignored by the web reviewer. Use type: "
                f"precompute under review:, or the top-level compute:"
            )
    display = _get(data, "display")
    listing = isinstance(display, Mapping) and display.get("layout") == "inline_list"
    for entry in _entries(_get(data, "compute")):
        label = _describe("top-level compute", entry)
        yield from _function_warning(label, entry, functions, profile)
        if not entry.get("function"):
            continue
        if functions.get(str(entry["function"])) == "external":
            yield f"{label} calls an outside service without being asked. Use a button"
            continue
        if not entry.get("refresh") and not _uses_memo(entry):
            if not listing:
                yield (
                    f"{label} only fills in blanks. Use type: precompute under "
                    f"review:, which runs for each record that is opened"
                )
            continue
        both = [name for name in _fields(entry) if name in edited]
        if both:
            yield (
                f"{label} replaces what the reviewer enters in {', '.join(both)}. Use "
                f"type: precompute to suggest a value, or write to another field"
            )


def compute_warnings(
    data: Any,
    *,
    functions: Mapping[str, str | None] | None = None,
    profile: str | None = None,
) -> list[str]:
    """Return a warning for each compute in *data* that breaks a rule of CIP-0044.

    :param data: A config mapping in either dialect, or an ``Interface``.
    :param functions: ``{name: effect}`` for the engine in use. By default, those of
        the configuration's ``compute_profile``.
    :param profile: The profile in use, if not the configuration's own.
    :return: One message for each problem, without repeats.
    """
    review = list(
        _review_entries([*_entries(_get(data, "review")), *_entries(_get(data, "scorer"))])
    )
    found = list(_store_status_warnings(data))
    if not _has_computes(data, review):
        return found

    profile = str(profile or _get(data, "compute_profile") or "restricted").strip()
    if functions is None:
        functions = profile_effects(profile)
    inputs = input_effects()

    found.extend(_input_warnings(data, functions, inputs, profile))
    found.extend(_saved_warnings(data))
    edited: set[str] = set()
    for item in review:
        kind = item.get("type")
        if kind == "precompute":
            for entry in _entries(item.get("specifications")):
                found.extend(_precompute_warnings(entry, functions, inputs, profile))
        elif kind == "postcompute":
            for entry in _entries(item.get("specifications")):
                found.append(
                    f"{_describe('postcompute', entry)} runs only when a record is left, "
                    f"and will be removed (CIP-0044). Use the top-level compute: for a "
                    f"value that follows an edit"
                )
        else:
            for entry in _button_computes(item):
                found.extend(
                    _function_warning(
                        _describe(f"{kind or 'review'} compute", entry),
                        entry,
                        functions,
                        profile,
                    )
                )
            if kind not in _DISPLAY_TYPES:
                edited.update(_fields(item))
    found.extend(_top_level_warnings(data, functions, profile, edited))
    return list(dict.fromkeys(found))


def _store_status_warnings(data: Any) -> Iterator[str]:
    """Problems with ``store_status:``, which is worked out for the whole stage."""
    if "store_status" not in data:
        return
    setting = _get(data, "store_status")
    if not isinstance(setting, bool):
        yield "store_status: must be true or false, so it is ignored"
    if setting is not True:
        return
    for key in SAVED_STORES:
        for spec in _store_specs(_get(data, key)):
            columns = spec.get("columns")
            if isinstance(columns, (list, tuple)) and "store_status" in columns:
                message = (
                    f"{key} columns: lists store_status, which store_status: true works "
                    f"out and does not save. Take it out of the list"
                )
                if spec.get("strict_columns") is not False:
                    # A strict store does not load a file with a column it does not list.
                    message += (
                        ", unless the saved file already has that column and "
                        "strict_columns is on"
                    )
                yield message


def _has_computes(data: Any, review: list[Mapping]) -> bool:
    """Whether *data* has any compute, so that the engine need not be loaded if not."""
    if any(_entries(_get(data, key)) for key in ("precompute", "compute", "postcompute")):
        return True
    if any(
        _button_computes(item) or item.get("type") in ("precompute", "postcompute")
        for item in review
    ):
        return True
    return any(
        "compute" in spec
        for key in (*INPUT_STORES, *SAVED_STORES)
        for spec in _store_specs(_get(data, key))
    )
