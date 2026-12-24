"""Named parameter variants of a study (CIP-002F).

A study may declare variants, each a small set of parameter changes::

    # _data/10_multiverse/variants.yml
    - name: k60
      set: {03_cluster: {n_vq: 60}}

This module reads and checks that file and works out, for each variant, the
first stage whose parameters it changes. That stage and its descendants are
the stages the variant owns; everything earlier is shared with the primary
run.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from referia.assess.compute.pipeline import (
    _load_referia_stage_metas,
    _store_path_key,
    discover_pipeline_edges,
)

__all__ = [
    "DEFAULT_VARIANTS_FILE",
    "StudyStages",
    "Variant",
    "VariantError",
    "check_variants",
    "first_changed_stage",
    "load_study_stages",
    "load_variants",
    "owned_stages",
    "stage_parameter_values",
]

DEFAULT_VARIANTS_FILE = "_data/10_multiverse/variants.yml"

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class VariantError(ValueError):
    """Raised when the variants file or a variant in it is invalid."""


@dataclass
class Variant:
    name: str
    set: dict[str, dict[str, Any]] = dc_field(default_factory=dict)


@dataclass
class StudyStages:
    """The study's stages in pipeline order, with their edges and frontmatter."""

    root: Path
    order: list[str]
    edges: list[dict[str, Any]]
    metas: dict[str, dict[str, Any]]

    def descendants(self, stage: str) -> set[str]:
        children: dict[str, set[str]] = {}
        for e in self.edges:
            children.setdefault(e["from"], set()).add(e["to"])
        seen: set[str] = set()
        todo = [stage]
        while todo:
            for child in children.get(todo.pop(), ()):
                if child not in seen:
                    seen.add(child)
                    todo.append(child)
        return seen


def load_study_stages(root: str | Path) -> StudyStages:
    """Order the stages under *root* without opening any stage table."""
    root_path = Path(root).expanduser().resolve()
    metas = {m["id"]: m for m in _load_referia_stage_metas(root_path)}
    found = discover_pipeline_edges(root_path, stages=list(metas.values()))
    return StudyStages(
        root=root_path,
        order=list(found["stages"]),
        edges=list(found["edges"]),
        metas=metas,
    )


def _parameters_path(stage: Mapping[str, Any]) -> Path | None:
    key = _store_path_key((stage.get("meta") or {}).get("parameters"))
    if not key:
        return None
    return Path(stage["path"]).parent / os.path.expandvars(key)


def stage_parameter_values(stage: Mapping[str, Any]) -> dict[str, Any] | None:
    """Current values in a stage's ``parameters`` store.

    Returns ``None`` when the stage declares no parameters store. A store
    holding a list of records is narrowed with the block's ``index`` and
    ``select`` keys, as the stage itself would load it.
    """
    path = _parameters_path(stage)
    if path is None:
        return None
    if not path.is_file():
        raise VariantError(f"{stage['id']}: parameters file {path} does not exist")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if data is None:
        return {}
    if isinstance(data, Mapping):
        return dict(data)
    if isinstance(data, list):
        block = (stage.get("meta") or {}).get("parameters") or {}
        index, select = block.get("index"), block.get("select")
        records = [r for r in data if isinstance(r, Mapping)]
        if index is not None and select is not None:
            records = [r for r in records if r.get(index) == select]
        if len(records) == 1:
            return dict(records[0])
        raise VariantError(
            f"{stage['id']}: cannot pick one parameter record from {path}"
            + (f" with {index} = {select!r}" if select is not None else "")
        )
    raise VariantError(f"{stage['id']}: {path} is not a mapping or a list of records")


def load_variants(
    study_root: str | Path, path: str | Path = DEFAULT_VARIANTS_FILE
) -> list[Variant]:
    """Read the variants file; an absent file means no variants."""
    file = Path(study_root).expanduser() / path
    if not file.is_file():
        return []
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    if data is None:
        return []
    if not isinstance(data, list):
        raise VariantError(f"{file}: expected a list of variants")
    variants: list[Variant] = []
    for i, entry in enumerate(data):
        if not isinstance(entry, Mapping) or "name" not in entry:
            raise VariantError(f"{file}: entry {i + 1} needs a name")
        extra = set(entry) - {"name", "set"}
        if extra:
            raise VariantError(f"variant {entry['name']!r}: unknown keys {sorted(extra)}")
        changes = entry.get("set") or {}
        if not isinstance(changes, Mapping) or not all(
            isinstance(v, Mapping) for v in changes.values()
        ):
            raise VariantError(
                f"variant {entry['name']!r}: set must map each stage to its parameters"
            )
        variants.append(
            Variant(
                name=str(entry["name"]),
                set={str(s): dict(p) for s, p in changes.items()},
            )
        )
    return variants


def check_variants(stages: StudyStages, variants: Sequence[Variant]) -> None:
    """Raise :class:`VariantError` for bad names, unknown stages or parameters."""
    seen: set[str] = set()
    for v in variants:
        if not _SAFE_NAME.match(v.name):
            raise VariantError(
                f"variant name {v.name!r} must be letters, digits, '.', '_' or '-' "
                "and start with a letter or digit"
            )
        if v.name in seen:
            raise VariantError(f"variant {v.name!r} is declared more than once")
        seen.add(v.name)
        for sid, params in v.set.items():
            if sid not in stages.metas:
                raise VariantError(
                    f"variant {v.name!r}: unknown stage {sid!r}; "
                    f"known stages: {', '.join(stages.order)}"
                )
            current = stage_parameter_values(stages.metas[sid])
            if current is None:
                raise VariantError(
                    f"variant {v.name!r}: stage {sid!r} declares no parameters store"
                )
            unknown = sorted(set(params) - set(current))
            if unknown:
                raise VariantError(
                    f"variant {v.name!r}: unknown parameters for {sid}: {', '.join(unknown)}"
                )


def first_changed_stage(stages: StudyStages, variant: Variant) -> str | None:
    """Earliest stage in pipeline order where *variant* changes a value."""
    for sid in stages.order:
        params = variant.set.get(sid)
        if not params:
            continue
        current = stage_parameter_values(stages.metas[sid]) or {}
        if any(current.get(k) != v for k, v in params.items()):
            return sid
    return None


def owned_stages(stages: StudyStages, variant: Variant) -> list[str]:
    """The first changed stage and its descendants, in pipeline order."""
    first = first_changed_stage(stages, variant)
    if first is None:
        return []
    owned = stages.descendants(first) | {first}
    return [s for s in stages.order if s in owned]
