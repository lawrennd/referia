"""Named parameter variants of a study (CIP-002F).

A study may declare variants, each a small set of parameter changes::

    # _data/10_multiverse/variants.yml
    - name: k60
      set: {03_cluster: {n_vq: 60}}

This module reads and checks that file and works out, for each variant, the
first stage whose parameters it changes. That stage and its descendants are
the stages the variant owns; everything earlier is shared with the primary
run.

:func:`build_variant_folder` lays out ``_variants/<name>/`` for one variant:
links (or copies) of the shared configs and stores, a real ``parameters.yml``
for each stage the variant owns, and nothing for the stores the variant will
write itself.

A variant may also reuse another variant's results (CIP-0045), so that work
they have in common is done once::

    - name: prompt_b_k60
      reuse: prompt_b
      set:
        02_extract: {prompt_variant: B_broader}
        03_cluster: {n_vq: 60}

It then owns only the stages from the first whose settings differ from
those of ``prompt_b``. Links to another variant's results that were made by
hand are recognised too.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from dataclasses import dataclass, field as dc_field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import yaml

from referia.assess.compute.pipeline import (
    READ_STORE_ROLES,
    WRITE_STORE_ROLES,
    _iter_nested_reads,
    _iter_role_stores,
    _load_referia_stage_metas,
    _store_path_key,
    discover_pipeline_edges,
)
from referia.assess.file_cache import FileCache
from referia.assess.row_records import stage_records_path
from referia.assess.snapshots import git_ignores
from referia.assess.study_code import all_files, declared_candidates, named_functions

__all__ = [
    "DEFAULT_VARIANTS_FILE",
    "StudyStages",
    "Variant",
    "VARIANTS_DIRNAME",
    "VARIANT_FILENAME",
    "SharedStoreError",
    "VariantError",
    "assert_writable_store",
    "build_variant_folder",
    "check_variants",
    "find_variant_root",
    "first_changed_stage",
    "load_study_stages",
    "load_variants",
    "is_primary_only",
    "is_safe_name",
    "owned_stages",
    "prepare_variants",
    "primary_only_stages",
    "record_stage_inputs",
    "read_variant_manifest",
    "remove_variant_folder",
    "reuse_sources",
    "stage_input_hashes",
    "stage_parameter_values",
    "variant_folder",
    "variant_freshness",
    "variant_status",
    "variant_statuses",
]

DEFAULT_VARIANTS_FILE = "_data/10_multiverse/variants.yml"
VARIANTS_DIRNAME = "_variants"
VARIANT_FILENAME = "variant.yml"
STAGE_INPUTS_KEY = "stage_inputs"
NEEDS_REFRESH_KEY = "needs_refresh"
REUSED_STAGES_KEY = "reused_stages"
# What the primary run is called where branches are listed.
PRIMARY_NAME = "primary"
PRIMARY_ONLY_KEY = "variants"
PRIMARY_ONLY = "primary_only"

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def is_safe_name(name: str) -> bool:
    """Whether *name* can be a variant's name, and so a folder's."""
    return bool(_SAFE_NAME.match(name))


class VariantError(ValueError):
    """Raised when the variants file or a variant in it is invalid."""


class SharedStoreError(VariantError):
    """Raised when a variant would write to a store it shares with the primary run.

    ``path`` is the store that was refused.
    """

    def __init__(self, message: str, path: Path) -> None:
        super().__init__(message)
        self.path = Path(path)


@dataclass
class Variant:
    name: str
    set: dict[str, dict[str, Any]] = dc_field(default_factory=dict)
    reuse: str | None = None


@dataclass
class StudyStages:
    """The study's stages in pipeline order, with their edges and frontmatter."""

    root: Path
    order: list[str]
    edges: list[dict[str, Any]]
    metas: dict[str, dict[str, Any]]

    def descendants(self, stage: str) -> set[str]:
        return self._reach(stage, "from", "to")

    def ancestors(self, stage: str) -> set[str]:
        return self._reach(stage, "to", "from")

    def _reach(self, stage: str, start: str, end: str) -> set[str]:
        following: dict[str, set[str]] = {}
        for e in self.edges:
            following.setdefault(e[start], set()).add(e[end])
        seen: set[str] = set()
        todo = [stage]
        while todo:
            for sid in following.get(todo.pop(), ()):
                if sid not in seen:
                    seen.add(sid)
                    todo.append(sid)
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
        extra = set(entry) - {"name", "set", "reuse"}
        if extra:
            raise VariantError(f"variant {entry['name']!r}: unknown keys {sorted(extra)}")
        changes = entry.get("set") or {}
        if not isinstance(changes, Mapping) or not all(
            isinstance(v, Mapping) for v in changes.values()
        ):
            raise VariantError(
                f"variant {entry['name']!r}: set must map each stage to its parameters"
            )
        reuse = entry.get("reuse")
        if reuse is not None and not isinstance(reuse, str):
            raise VariantError(f"variant {entry['name']!r}: reuse must name one variant")
        variants.append(
            Variant(
                name=str(entry["name"]),
                set={str(s): dict(p) for s, p in changes.items()},
                reuse=reuse,
            )
        )
    return variants


def is_primary_only(meta: Mapping[str, Any] | None) -> bool:
    """Whether stage frontmatter carries ``variants: primary_only``.

    Any other value of the ``variants`` key is an error, so a typo cannot
    silently leave a stage owned by variants.
    """
    value = (meta or {}).get(PRIMARY_ONLY_KEY)
    if value is None:
        return False
    if value != PRIMARY_ONLY:
        raise VariantError(
            f"stage frontmatter {PRIMARY_ONLY_KEY}: {value!r} is not recognised; "
            f"the only value is {PRIMARY_ONLY!r}"
        )
    return True


def primary_only_stages(stages: StudyStages) -> set[str]:
    """Ids of the stages marked ``variants: primary_only``."""
    out: set[str] = set()
    for sid, entry in stages.metas.items():
        try:
            if is_primary_only(entry.get("meta")):
                out.add(sid)
        except VariantError as exc:
            raise VariantError(f"stage {sid!r}: {exc}") from exc
    return out


def check_variants(stages: StudyStages, variants: Sequence[Variant]) -> None:
    """Raise :class:`VariantError` for bad names, unknown stages or parameters.

    A ``set`` on a primary-only stage is an error, as is a primary-only stage
    with a descendant the variant would own: the descendant would read a
    primary store that the variant never rebuilds.
    """
    marked = primary_only_stages(stages)
    seen: set[str] = set()
    for v in variants:
        if not is_safe_name(v.name):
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
            if sid in marked:
                raise VariantError(
                    f"variant {v.name!r}: stage {sid!r} is primary-only and "
                    "cannot be changed by a variant"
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
        reach = _changed_and_later_stages(stages, v)
        for sid in sorted(marked & reach):
            blocked = sorted((stages.descendants(sid) & reach) - marked)
            if blocked:
                raise VariantError(
                    f"variant {v.name!r}: primary-only stage {sid!r} has "
                    f"descendants the variant would own ({', '.join(blocked)}); "
                    "they would read a primary store the variant never rebuilds"
                )
    _check_reuse(stages, variants)


def _check_reuse(stages: StudyStages, variants: Sequence[Variant]) -> None:
    """Raise :class:`VariantError` for a ``reuse`` that cannot work or would do nothing."""
    by_name = {v.name: v for v in variants}
    for v in variants:
        if v.reuse is None:
            continue
        if v.reuse == v.name:
            raise VariantError(f"variant {v.name!r} reuses itself")
        passed = [v.name]
        source: str | None = v.reuse
        while source is not None:
            if source not in by_name:
                raise VariantError(f"variant {passed[-1]!r} reuses unknown variant {source!r}")
            if source in passed:
                raise VariantError(
                    f"variants reuse each other in a circle: {', '.join([*passed, source])}"
                )
            passed.append(source)
            source = by_name[source].reuse
        reused = reuse_sources(stages, v, variants)
        if not reused:
            raise VariantError(
                f"variant {v.name!r} shares nothing with {v.reuse!r} beyond what the "
                "primary run provides, so it cannot reuse it"
            )
        if not set(owned_stages(stages, v)) - set(reused):
            raise VariantError(
                f"variant {v.name!r} has the same settings as {v.reuse!r}, so it has no "
                "stages of its own to run"
            )


def first_changed_stage(stages: StudyStages, variant: Variant) -> str | None:
    """Earliest stage in pipeline order where *variant* changes a value."""
    changed = _changed_stages(stages, variant.set)
    return next((sid for sid in stages.order if sid in changed), None)


def _changed_stages(stages: StudyStages, changes: Mapping[str, Any]) -> set[str]:
    """Stages to which *changes* gives a value that differs from their own."""
    return _stages_with_new_settings(stages, {}, changes)


def _changed_and_later_stages(stages: StudyStages, variant: Variant) -> set[str]:
    out = _changed_stages(stages, variant.set)
    for sid in list(out):
        out |= stages.descendants(sid)
    return out


def owned_stages(stages: StudyStages, variant: Variant) -> list[str]:
    """Every changed stage and its descendants, in pipeline order.

    The changed stages need not follow from one another.

    Stages marked ``variants: primary_only`` are never owned: a variant folder
    links their stores from the primary run.
    """
    owned = _changed_and_later_stages(stages, variant) - primary_only_stages(stages)
    return [s for s in stages.order if s in owned]


def reuse_sources(
    stages: StudyStages, variant: Variant, declared: Sequence[Variant]
) -> dict[str, str]:
    """``{stage: variant that runs it}`` for the stages *variant* reuses.

    These are the stages both variants would own whose settings, and whose
    upstream settings, are the same. When the variant named by ``reuse``
    reuses a stage itself, the one that runs it is given.
    """
    if variant.reuse is None:
        return {}
    source = next(v for v in declared if v.name == variant.reuse)
    full = owned_stages(stages, variant)
    own = _stages_with_new_settings(stages, source.set, variant.set)
    own |= set(full) - set(owned_stages(stages, source))
    for sid in list(own):
        own |= stages.descendants(sid)
    further = reuse_sources(stages, source, declared)
    return {sid: further.get(sid, source.name) for sid in full if sid not in own}


# ---------------------------------------------------------------------------
# Variant folders
# ---------------------------------------------------------------------------


def _mirror_path(root: Path, key: str, *, stage: str) -> Path | None:
    """Study-relative path for a store key, or ``None`` when it is absolute.

    An absolute path reads the same from the variant folder, so it needs no
    mirroring. A relative path that climbs out of the study would land
    somewhere else from inside ``_variants/<name>/``, so it is refused.
    """
    expanded = Path(os.path.expandvars(key))
    if expanded.is_absolute():
        return None
    rel = Path(os.path.normpath(expanded))
    if rel.parts and rel.parts[0] == "..":
        raise VariantError(
            f"{stage}: store path {key!r} leaves the study root, "
            "so a variant folder cannot hold its own copy"
        )
    return rel


def _stage_store_keys(
    meta: Mapping[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    """``(written, read, parameters)`` store path keys declared by a stage."""
    written = [k for _, k in _iter_role_stores(meta, WRITE_STORE_ROLES)]
    read = [k for _, k in _iter_role_stores(meta, READ_STORE_ROLES)]
    read += [path for _, path, is_pattern in _iter_nested_reads(meta) if not is_pattern]
    params = _store_path_key(meta.get("parameters"))
    return written, read, [params] if params else []


def _stages_with_new_settings(
    stages: StudyStages, old: Mapping[str, Any], new: Mapping[str, Any]
) -> set[str]:
    """Stages to which two ``set`` mappings give different parameter values.

    A key one mapping leaves out has the primary's value, so declaring a
    value the primary already has is not a difference.
    """
    out: set[str] = set()
    for sid in set(old) | set(new):
        if sid not in stages.metas:
            continue
        current = stage_parameter_values(stages.metas[sid]) or {}
        before, after = old.get(sid) or {}, new.get(sid) or {}
        if any(
            before.get(k, current.get(k)) != after.get(k, current.get(k))
            for k in set(before) | set(after)
        ):
            out.add(sid)
    return out


def _result_paths(folder: Path, stages: StudyStages, stage_id: str) -> list[Path]:
    """Files in the variant folder that hold a stage's own rows: outputs, cache, row records."""
    meta = stages.metas[stage_id]["meta"]
    keys = [k for _, k in _iter_role_stores(meta, WRITE_STORE_ROLES | {"cache"})]
    rels = [_mirror_path(folder, key, stage=stage_id) for key in keys]
    return [folder / rel for rel in rels if rel is not None] + [
        stage_records_path(folder, stage_id)
    ]


def _release_shared(path: Path, source: Path) -> None:
    """Remove a link to, or an unaltered copy of, *source*, the primary's file."""
    if path.is_symlink():
        path.unlink()
    elif path.exists() and _content_hash(path) == _content_hash(source):
        shutil.rmtree(path) if path.is_dir() else path.unlink()


def _carry_over(
    folder: Path,
    previous: Mapping[str, Any],
    variant: Variant,
    stages: StudyStages,
    owned: Sequence[str],
) -> dict[str, Any]:
    """What a rebuilt folder keeps from its *previous* manifest.

    Input records are kept for the stages whose settings, and whose upstream
    settings, are as before. The others keep their files but, where those hold
    rows, are listed under ``needs_refresh``: a run would skip the filled rows
    and leave results made with the old settings.

    A stage the variant did not own before gives up its link to, or copy of,
    the primary's output (or that of the variant it reused), so that the
    variant computes its own.
    """
    before = set(previous["owned_stages"])
    reused = previous.get(REUSED_STAGES_KEY) or {}
    for sid in owned:
        if sid not in before:
            source = folder.parent / reused[sid] if sid in reused else stages.root
            for path in _result_paths(folder, stages, sid):
                _release_shared(path, source / path.relative_to(folder))
    affected = _stages_with_new_settings(stages, previous.get("set") or {}, variant.set)
    # Changed, yet left to the primary run: the stages after it read the wrong results.
    affected |= _changed_stages(stages, variant.set) - before - set(reused)
    for sid in list(affected):
        affected |= stages.descendants(sid)
    affected |= set(owned) - before
    pending = set(previous.get(NEEDS_REFRESH_KEY) or [])
    needs = [
        sid for sid in owned
        if sid in pending
        or (sid in affected and any(p.exists() for p in _result_paths(folder, stages, sid)))
    ]
    records = {
        sid: record for sid, record in (previous.get(STAGE_INPUTS_KEY) or {}).items()
        if sid in owned and sid not in affected
    }
    kept: dict[str, Any] = {}
    if records:
        kept[STAGE_INPUTS_KEY] = records
    if needs:
        kept[NEEDS_REFRESH_KEY] = needs
    return kept


def _place_shared(source: Path, target: Path, mode: str) -> None:
    """Link or copy *source* to *target*.

    A real existing *target* is kept in link mode; in copy mode it is
    replaced when its content no longer matches *source*.
    """
    if not source.exists():
        return
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        if mode != "copy" or _content_hash(target) == _content_hash(source):
            return
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    if mode == "link":
        target.symlink_to(os.path.relpath(source, target.parent))
    elif source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def _variant_parameters(stage: Mapping[str, Any], changes: Mapping[str, Any]) -> Any:
    """The stage's parameters file content with *changes* applied."""
    path = _parameters_path(stage)
    if path is None:
        raise VariantError(f"stage {stage.get('id')} declares no parameters file")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(data, Mapping) or data is None:
        merged = dict(data or {})
        merged.update(changes)
        return merged
    block = (stage.get("meta") or {}).get("parameters") or {}
    index, select = block.get("index"), block.get("select")
    records = [dict(r) if isinstance(r, Mapping) else r for r in data]
    for record in records:
        if not isinstance(record, dict):
            continue
        if index is None or select is None or record.get(index) == select:
            record.update(changes)
            break
    return records


def build_variant_folder(
    study_root: str | Path,
    variant: Variant,
    stages: StudyStages,
    *,
    mode: str = "link",
    declared: Sequence[Variant] | None = None,
) -> Path:
    """Create or refresh ``_variants/<variant.name>/`` and return its path.

    Stage configs, shared stores (those written before the variant's first
    changed stage, plus inputs no stage writes) and the parameter files of
    stages the variant does not own are links to the primary study, or copies
    when ``mode="copy"``. Each owned stage gets a real ``parameters.yml`` in
    either mode, because Save writes that file with the stage's output: the
    primary's values, with the variant's changes applied. Stores written by owned stages are left absent until
    the variant runs; any that already exist are never touched. Rebuilding
    after the variant's settings change marks the stages that hold results
    from the old settings as needing a refresh.

    *declared* is every variant of the study. It is needed when *variant*
    reuses another's results; those are linked or copied from that variant's
    folder, which must have been built already.

    Refused unless ``_variants/`` is git-ignored, since variant folders hold
    study text.
    """
    if mode not in ("link", "copy"):
        raise VariantError(f"mode must be 'link' or 'copy', not {mode!r}")
    declared = [variant] if declared is None else list(declared)
    check_variants(stages, declared)
    root = Path(study_root).expanduser().resolve()
    if root != stages.root:
        raise VariantError(f"stages were read from {stages.root}, not {root}")
    owned = owned_stages(stages, variant)
    if not owned:
        raise VariantError(
            f"variant {variant.name!r} changes no parameter value, so it has no "
            "stages of its own to run"
        )
    sources = reuse_sources(stages, variant, declared)
    owned = [sid for sid in owned if sid not in sources]
    probe = f"{VARIANTS_DIRNAME}/{variant.name}/{VARIANT_FILENAME}"
    if git_ignores(root, probe) is False:
        raise VariantError(
            f"{VARIANTS_DIRNAME}/ is not ignored by git in {root}; variant folders "
            f"hold study text, so add '{VARIANTS_DIRNAME}/' to .gitignore"
        )

    # Work out every path before touching the disk, so a refusal leaves
    # nothing half built.
    owned_set = set(owned)
    owned_outputs: set[Path] = set()
    shared: list[Path] = []
    for sid in stages.order:
        written, read, params = _stage_store_keys(stages.metas[sid]["meta"])
        for key in written:
            rel = _mirror_path(root, key, stage=sid)
            if sid in owned_set:
                if rel is None:
                    raise VariantError(
                        f"{sid}: output {key!r} is an absolute path, so the variant "
                        "would overwrite the primary run's file"
                    )
                owned_outputs.add(rel)
            elif rel is not None:
                shared.append(rel)
        for key in read + params:
            rel = _mirror_path(root, key, stage=sid)
            if rel is not None:
                shared.append(rel)
        if sid not in owned_set:
            shared.append(stage_records_path(root, sid).relative_to(root))
    for sid in stages.order:
        shared.append(Path(stages.metas[sid]["path"]).relative_to(root))
    changed: dict[str, Path] = {}
    for sid in owned:
        if not variant.set.get(sid):
            continue
        rel = _mirror_path(
            root, _store_path_key(stages.metas[sid]["meta"]["parameters"]) or "", stage=sid
        )
        if rel is None:
            raise VariantError(
                f"{sid}: parameters file is an absolute path, so the variant "
                "cannot hold its own values"
            )
        changed[sid] = rel
    shared_paths = [p for p in dict.fromkeys(shared) if p not in owned_outputs]

    folder = root / VARIANTS_DIRNAME / variant.name
    previous = read_variant_manifest(folder)
    reused = _reused_files(folder, sources, stages)
    clash = sorted(str(rel) for rel in reused if rel in owned_outputs)
    if clash:
        raise VariantError(
            f"variant {variant.name!r} cannot reuse {', '.join(clash)}: a stage of its "
            "own writes there too"
        )
    _check_sources_built(folder, sources, stages, declared)
    _release_own_copies(folder, sources, stages, previous)
    folder.mkdir(parents=True, exist_ok=True)
    kept = _carry_over(folder, previous, variant, stages, owned) if previous else {}
    real_params = set(changed.values())
    owned_params = {
        _mirror_path(root, key, stage=sid)
        for sid in owned
        for key in _stage_store_keys(stages.metas[sid]["meta"])[2]
    }
    for rel in shared_paths:
        if rel not in real_params and rel not in reused:
            _place_shared(root / rel, folder / rel, "copy" if rel in owned_params else mode)
    for rel, source in reused.items():
        _place_shared(source, folder / rel, mode)
    for sid, rel in changed.items():
        target = folder / rel
        if target.is_symlink():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        content = _variant_parameters(stages.metas[sid], variant.set[sid])
        target.write_text(yaml.safe_dump(content, sort_keys=False), encoding="utf-8")

    manifest: dict[str, Any] = {
        "name": variant.name,
        "mode": mode,
        "primary_root": str(root),
        "first_changed_stage": first_changed_stage(stages, variant),
        "owned_stages": owned,
        "set": variant.set,
        **({"reuse": variant.reuse, REUSED_STAGES_KEY: sources} if sources else {}),
        **kept,
    }
    _write_manifest(folder, manifest)
    return folder


def _reused_files(
    folder: Path, sources: Mapping[str, str], stages: StudyStages
) -> dict[Path, Path]:
    """``{path in the folder: the file it comes from}`` for declared reuse."""
    out: dict[Path, Path] = {}
    for sid, name in sources.items():
        written, _, params = _stage_store_keys(stages.metas[sid]["meta"])
        rels = [_mirror_path(folder, key, stage=sid) for key in written + params]
        rels.append(stage_records_path(folder, sid).relative_to(folder))
        for rel in rels:
            if rel is not None:
                out[rel] = folder.parent / name / rel
    return out


def _check_sources_built(
    folder: Path, sources: Mapping[str, str], stages: StudyStages, declared: Sequence[Variant]
) -> None:
    """Refuse to reuse a folder that is missing or was built with other settings."""
    by_name = {v.name: v for v in declared}
    for name in dict.fromkeys(sources.values()):
        built = read_variant_manifest(folder.parent / name)
        if built is None:
            raise VariantError(
                f"variant {folder.name!r} reuses {name!r}, but {name!r} has not been "
                "built; run it first"
            )
        if _stages_with_new_settings(stages, built.get("set") or {}, by_name[name].set):
            raise VariantError(
                f"variant {folder.name!r} reuses {name!r}, but {name!r} was built with "
                "other settings; run it first"
            )


def _release_own_copies(
    folder: Path,
    sources: Mapping[str, str],
    stages: StudyStages,
    previous: Mapping[str, Any] | None,
) -> None:
    """Make way for reused files, but never by removing results the variant made itself."""
    if previous is None:
        return
    was_reused = previous.get(REUSED_STAGES_KEY) or {}
    own: list[str] = []
    release: list[tuple[Path, Path]] = []
    for sid, name in sources.items():
        if sid in was_reused:
            continue  # links, or copies the builder made
        for path in _result_paths(folder, stages, sid):
            source = folder.parent / name / path.relative_to(folder)
            if path.is_symlink() or not path.exists():
                continue
            if _content_hash(path) == _content_hash(source):
                release.append((path, source))
            elif sid not in own:
                own.append(sid)
    if own:
        raise VariantError(
            f"variant {folder.name!r} has its own results for {', '.join(own)}, which "
            "reuse would replace; move them away, or remove the folder with "
            f"'referia variants clean {folder.name}'"
        )
    for path, source in release:
        _release_shared(path, source)
    for sid in sources:
        params = _store_path_key(stages.metas[sid]["meta"].get("parameters"))
        rel = _mirror_path(folder, params, stage=sid) if params else None
        # The variant's own parameters file was made by the builder.
        if rel is not None and sid not in was_reused and (folder / rel).is_file():
            (folder / rel).unlink()


def read_variant_manifest(root: str | Path) -> dict[str, Any] | None:
    """The ``variant.yml`` of the variant folder at *root*, or ``None`` for a primary study."""
    path = Path(root).expanduser() / VARIANT_FILENAME
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        raise VariantError(f"{path} is not a mapping")
    missing = [k for k in ("name", "primary_root", "owned_stages") if not data.get(k)]
    if missing:
        raise VariantError(f"{path} has no {', '.join(missing)}")
    return dict(data)


def find_variant_root(path: str | Path) -> Path | None:
    """The variant folder containing *path* (a file or folder), or ``None``.

    Walks up from *path* looking for ``variant.yml``, so a page in a
    sub-folder of a variant still finds its variant. A primary study has no
    manifest and gives ``None``.
    """
    here = Path(os.path.abspath(Path(path).expanduser()))
    for folder in (here, *here.parents):
        if (folder / VARIANT_FILENAME).is_file():
            return folder
    return None


def assert_writable_store(path: str | Path, study_root: str | Path) -> None:
    """Raise :class:`SharedStoreError` unless *path* is safe to write from a variant.

    *study_root* is the variant folder. A store is refused when it is a link,
    or lies under a link, or resolves outside the variant folder: writing to
    it would change the primary run's file. A store that does not exist yet
    is fine when its location is inside the folder. Referia's save paths and
    the runner both call this, so the rule has one home.
    """
    root = Path(os.path.abspath(Path(study_root).expanduser()))
    real_root = root.resolve()
    target = Path(os.path.abspath(Path(path).expanduser() if Path(path).is_absolute() else root / path))
    try:
        parts = target.relative_to(root).parts
    except ValueError:
        parts = ()
    here = root
    for part in parts:
        here = here / part
        if here.is_symlink():
            raise SharedStoreError(
                f"{here} is a link to {here.resolve()}; the store is shared with the "
                "primary run and must not be written from a variant",
                target,
            )
    resolved = target.resolve()
    try:
        resolved.relative_to(real_root)
    except ValueError:
        raise SharedStoreError(
            f"{target} resolves to {resolved}, outside the variant folder {real_root}; "
            "the store is shared with the primary run",
            target,
        ) from None


# ---------------------------------------------------------------------------
# Commands: prepare, list and remove variant folders
# ---------------------------------------------------------------------------


def variant_folder(study_root: str | Path, name: str) -> Path:
    """``<study_root>/_variants/<name>``; *name* must be a safe folder name."""
    if not _SAFE_NAME.match(str(name)):
        raise VariantError(f"{name!r} is not a variant name")
    return Path(study_root).expanduser().resolve() / VARIANTS_DIRNAME / str(name)


def refuse_variant_study(root: Path) -> None:
    if read_variant_manifest(root) is not None:
        raise VariantError(
            f"{root} is a variant folder; give the primary study as --root"
        )


def prepare_variants(
    study_root: str | Path,
    names: Sequence[str] | None = None,
    *,
    variants_file: str | Path = DEFAULT_VARIANTS_FILE,
) -> list[Path]:
    """Build or refresh the folders of the named variants (all when *names* is ``None``).

    Every variant is checked before any folder is touched. A folder that
    already exists keeps the mode (link or copy) it was built with. A variant
    comes after any it reuses, in the order they should run.
    """
    root = Path(study_root).expanduser().resolve()
    refuse_variant_study(root)
    declared = load_variants(root, variants_file)
    if not declared:
        raise VariantError(f"no variants declared in {root / variants_file}")
    stages = load_study_stages(root)
    check_variants(stages, declared)
    by_name = {v.name: v for v in declared}
    wanted = list(by_name) if names is None else list(names)
    unknown = [n for n in wanted if n not in by_name]
    if unknown:
        raise VariantError(
            f"unknown variant(s) {', '.join(unknown)}; declared: {', '.join(by_name)}"
        )
    for name in wanted:
        if not owned_stages(stages, by_name[name]):
            raise VariantError(
                f"variant {name!r} changes no parameter value, so it has no "
                "stages of its own to run"
            )
    folders = []
    for name in _sources_first(stages, wanted, declared):
        existing = read_variant_manifest(variant_folder(root, name))
        mode = (existing or {}).get("mode") or "link"
        folders.append(build_variant_folder(
            root, by_name[name], stages, mode=mode, declared=declared
        ))
    return folders


def _sources_first(
    stages: StudyStages, names: Sequence[str], declared: Sequence[Variant]
) -> list[str]:
    """*names* in their own order, but with each variant after those it reuses."""
    by_name = {v.name: v for v in declared}
    out: list[str] = []

    def add(name: str) -> None:
        if name in out:
            return
        for source in dict.fromkeys(reuse_sources(stages, by_name[name], declared).values()):
            if source in names:
                add(source)
        out.append(name)

    for name in names:
        add(name)
    return out


def variant_statuses(
    study_root: str | Path, *, variants_file: str | Path = DEFAULT_VARIANTS_FILE
) -> list[dict[str, Any]]:
    """One entry per declared variant, then any folder no longer declared.

    Each entry has ``name``, ``first_changed_stage``, ``mode`` (``None`` until
    built), ``declared``, ``built``, ``last_run``, ``state`` and, from
    :func:`variant_freshness`, ``status``, ``changed``, ``rerun_from`` and
    ``reused``.
    """
    from referia.assess.run_record import latest_run_summary

    root = Path(study_root).expanduser().resolve()
    refuse_variant_study(root)
    declared = load_variants(root, variants_file)
    stages = load_study_stages(root) if declared else None
    entries = []
    seen = _Seen()  # variants share files, and may reuse each other
    for name, variant, folder in declared_and_built(root, declared):
        manifest = read_variant_manifest(folder) if folder is not None else None
        if variant is not None and stages is not None:
            first = first_changed_stage(stages, variant)
        else:
            first = (manifest or {}).get("first_changed_stage")
        last = latest_run_summary(folder) if folder is not None else None
        if manifest is None:
            state = "not built"
        elif last is None:
            state = "not run"
        else:
            state = str(last.get("state"))
        if folder is None or manifest is None:
            fresh: dict[str, Any] = {"status": "not_run", "changed": [], "rerun_from": None, "reused": {}}
        else:
            fresh = _against_declaration(_freshness(folder, seen), manifest, variant, stages)
        entries.append({
            "name": name,
            "first_changed_stage": first,
            "mode": (manifest or {}).get("mode"),
            "declared": variant is not None,
            "built": manifest is not None,
            "last_run": None if last is None else {
                "run_id": last.get("run_id"),
                "started_at": last.get("started_at"),
                "finished_at": last.get("finished_at"),
            },
            "state": state,
            "status": fresh["status"],
            "changed": list(fresh["changed"]),
            "rerun_from": fresh["rerun_from"],
            "reused": dict(fresh["reused"]),
        })
    return entries


def declared_and_built(
    root: Path, declared: Sequence[Variant]
) -> list[tuple[str, Variant | None, Path | None]]:
    """``(name, declaration, folder)`` for each variant: as declared, then other folders.

    The declaration is ``None`` for a folder no longer declared, and the
    folder is ``None`` until it is built.
    """
    by_name = {v.name: v for v in declared}
    base = root / VARIANTS_DIRNAME
    built = sorted(
        p.name for p in base.iterdir() if (p / VARIANT_FILENAME).is_file()
    ) if base.is_dir() else []
    return [
        (name, by_name.get(name), base / name if name in built else None)
        for name in dict.fromkeys([*by_name, *built])
    ]


def settings_changed_since_build(
    stages: StudyStages, manifest: Mapping[str, Any], variant: Variant
) -> set[str]:
    """Stages whose declared settings differ from those the folder was built with."""
    return _stages_with_new_settings(stages, manifest.get("set") or {}, variant.set)


def _against_declaration(
    fresh: dict[str, Any],
    manifest: Mapping[str, Any],
    variant: Variant | None,
    stages: StudyStages | None,
) -> dict[str, Any]:
    """*fresh*, or ``out_of_date`` when the folder was built with other settings.

    :func:`variant_freshness` knows only the folder. A variant edited in the
    variants file since then has results for settings it no longer declares.
    """
    if variant is None or stages is None:
        return fresh
    differ = settings_changed_since_build(stages, manifest, variant)
    if not differ:
        return fresh
    notes = [
        f"{sid}: settings changed since the folder was built"
        for sid in stages.order if sid in differ
    ]
    out = {**fresh, "changed": notes + list(fresh["changed"])}
    if fresh["status"] != "not_run":
        out["status"] = "out_of_date"
        stale = differ | ({fresh["rerun_from"]} - {None})
        out["rerun_from"] = next(sid for sid in stages.order if sid in stale)
    return out


def remove_variant_folder(study_root: str | Path, name: str) -> Path:
    """Delete ``_variants/<name>/`` without following any link inside it.

    Links are removed, never their targets, so the primary study is left
    untouched. Refused when the folder is itself a link, has no
    ``variant.yml``, or a run holds its lock.
    """
    from referia.assess.runner import read_active_run_lock

    root = Path(study_root).expanduser().resolve()
    refuse_variant_study(root)
    folder = variant_folder(root, name)
    if folder.is_symlink():
        raise VariantError(f"{folder} is a link; remove it by hand")
    if not (folder / VARIANT_FILENAME).is_file():
        raise VariantError(f"{folder} is not a variant folder (no {VARIANT_FILENAME})")
    lock = read_active_run_lock(folder)
    if lock is not None:
        raise VariantError(
            f"run {lock.get('run_id')!r} is active in {folder}; stop it before removing"
        )
    users = _used_by(folder)
    if users:
        raise VariantError(
            f"the results in {folder} are reused by {', '.join(users)}; remove "
            f"{'it' if len(users) == 1 else 'them'} first"
        )
    shutil.rmtree(folder)
    return folder


def _used_by(folder: Path) -> list[str]:
    """Other variants that link to, or declare that they reuse, results in *folder*."""
    real = folder.resolve()
    users = []
    for other in sorted(p for p in folder.parent.iterdir() if p.is_dir() and p != folder):
        try:
            manifest = read_variant_manifest(other) or {}
        except (VariantError, OSError, yaml.YAMLError):
            manifest = {}
        if folder.name in (manifest.get(REUSED_STAGES_KEY) or {}).values() or any(
            _link_target(Path(where) / name, other, real)
            for where, dirs, files in os.walk(other)
            for name in dirs + files
        ):
            users.append(other.name)
    return users


def _link_target(path: Path, folder: Path, within: Path) -> bool:
    """Whether *path* is a link out of *folder* that leads into *within*."""
    if not path.is_symlink():
        return False
    try:
        return path.resolve().is_relative_to(within)
    except (OSError, RuntimeError):
        return False


# ---------------------------------------------------------------------------
# Keeping variants current: hashes of the shared inputs each owned stage read
# ---------------------------------------------------------------------------

VARIANT_FRESHNESS = ("current", "out_of_date", "not_run")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _content_hash(path: Path, cache: FileCache | None = None) -> str | None:
    """sha256 of a file; of each file's relative path and hash for a folder; ``None`` if absent.

    With *cache*, only files that have changed are read again.
    """
    def digest(file: Path) -> str:
        return cache.get(file, _hash_file) if cache else _file_sha256(file)

    if path.is_dir():
        h = hashlib.sha256()
        for sub in sorted(p for p in path.rglob("*") if p.is_file()):
            h.update(str(sub.relative_to(path)).encode("utf-8") + b"\0")
            h.update(digest(sub).encode("ascii") + b"\n")
        return "dir:" + h.hexdigest()
    if path.is_file():
        return digest(path)
    return None


def _hash_file(path: Path) -> str:
    return _file_sha256(path)


def _same_yaml(a: Path, b: Path) -> bool:
    """Whether two YAML files hold the same values, however they are formatted."""
    if not (a.is_file() and b.is_file()):
        return False
    return yaml.safe_load(a.read_text(encoding="utf-8")) == yaml.safe_load(
        b.read_text(encoding="utf-8")
    )


def _resolved_reads(
    folder: Path, primary: Path, stage: Mapping[str, Any], cache: FileCache | None = None
) -> list[str]:
    """Store paths the stage reads once ``inherit`` is resolved."""
    return _resolved_stage(folder, primary, stage, cache)[0]


def _resolved_stage(
    folder: Path, primary: Path, stage: Mapping[str, Any], cache: FileCache | None = None
) -> tuple[list[str], list[str]]:
    """Store paths the stage reads, and functions it names, with ``inherit`` resolved.

    A stage that inherits its input declares no store of its own, so its
    frontmatter alone does not say what it reads. The resolved interface does,
    with ``along`` and ``ignore`` applied, and opening it loads no store. The
    folder's configs may be links into *primary*, so both are allowed roots.

    Opening it parses the config of every stage it inherits from, which takes
    most of the time of a listing. With *cache*, the answer is kept until one of
    those files changes, and serves every variant that links to the same ones.
    """
    path = Path(stage["path"])
    config = path.resolve()
    # Absolute paths may differ between folders, so those answers are kept for one.
    keys = [("reads", config, None), ("reads", config, folder)]
    if cache is not None:
        for key in keys:
            reads, functions, configs = cache.recall(key) or ([], [], {})
            if configs and all((folder / rel).resolve() == real for rel, real in configs.items()):
                return list(reads), list(functions)
    started = time.time_ns()
    interface = _open_interface(folder, primary, stage)
    reads = _interface_reads(interface, folder)
    functions = named_functions(interface)
    configs = _config_files(interface, stage, folder)
    if cache is not None and configs:
        portable = not any(os.path.isabs(os.path.expandvars(key)) for key in reads)
        cache.remember(
            keys[0] if portable else keys[1],
            (reads, functions, configs),
            configs.values(),
            started,
        )
    return list(reads), list(functions)


def _open_interface(folder: Path, primary: Path, stage: Mapping[str, Any]) -> Any:
    from referia.config.interface import Interface

    path = Path(stage["path"])
    try:
        return Interface.from_file(
            user_file=path.name,
            directory=str(path.parent),
            allowed_roots=[str(folder), str(primary)],
        )
    except Exception as exc:
        raise VariantError(f"{stage['id']}: cannot read the stage config: {exc}") from exc


def _config_files(
    interface: Any, stage: Mapping[str, Any], folder: Path
) -> dict[str, Path] | None:
    """The configs *interface* came from, by path from *folder*; ``None`` if not known."""
    if (stage.get("meta") or {}).get("inherit") and getattr(interface, "_parent", None) is None:
        return None
    out = {}
    while interface is not None:
        name, directory = interface.user_file, interface.directory
        if not isinstance(name, str) or not directory:
            return None
        path = Path(os.path.abspath(os.path.join(directory, name)))
        out[os.path.relpath(path, folder)] = path.resolve()
        interface = interface._parent
    return out


def _interface_reads(interface: Any, folder: Path) -> list[str]:
    keys: list[str] = []

    def collect(block: Any) -> None:
        if isinstance(block, Mapping):
            key = _store_path_key(block)
            if key:
                keys.append(key)
            collect(block.get("specifications"))
        elif isinstance(block, list):
            for item in block:
                collect(item)

    for role in sorted(READ_STORE_ROLES):
        if role in interface:
            collect(interface[role])
    # Stores reached through ``inherit`` carry the folder's own path.
    out = []
    for key in keys:
        full = Path(os.path.normpath(os.path.expandvars(key)))
        if full.is_absolute() and full.is_relative_to(folder):
            key = str(full.relative_to(folder))
        out.append(key)
    return list(dict.fromkeys(out))


def _shared_inputs(
    folder: Path,
    manifest: Mapping[str, Any],
    stages: StudyStages,
    *,
    only: str | None = None,
    cache: FileCache | None = None,
) -> dict[str, dict[str, tuple[Path, Path]]]:
    """``{stage: {key: (path read by the run, primary path now)}}`` for each owned stage.

    With *only*, just that stage. The shared inputs of an owned stage are its
    config, the stores it reads (through ``inherit`` too) that no owned stage
    writes, and its parameters file. Parameters inherited from another owned
    stage are that stage's to track. The variant's own
    parameters file is made from the primary's, and Save may reformat it, so
    the primary's is hashed instead unless the variant's was edited to hold
    other values.

    A store reused from another variant is a shared input as well, compared
    with that variant's file and not the primary's. Its parameters are left to
    that variant to track.
    """
    primary = Path(manifest["primary_root"])
    owned = [s for s in manifest["owned_stages"] if s in stages.metas]
    changes = manifest.get("set") or {}
    owned_files: set[Path] = set()
    for sid in owned:
        written, _, params = _stage_store_keys(stages.metas[sid]["meta"])
        for key in written + params:
            rel = _mirror_path(folder, key, stage=sid)
            if rel is not None:
                owned_files.add(rel)
    declared_reuse = {
        sid: name for sid, name in (manifest.get(REUSED_STAGES_KEY) or {}).items()
        if sid in stages.metas
    }
    reused = _reused_files(folder, declared_reuse, stages)
    reused_params = {
        _mirror_path(folder, key, stage=sid)
        for sid in declared_reuse
        for key in _stage_store_keys(stages.metas[sid]["meta"])[2]
    }
    out: dict[str, dict[str, tuple[Path, Path]]] = {}
    for sid in owned:
        if only is not None and sid != only:
            continue
        _, _, params = _stage_store_keys(stages.metas[sid]["meta"])
        md = Path(stages.metas[sid]["path"]).relative_to(stages.root)
        entries = {str(md): (folder / md, primary / md)}
        for key in _resolved_reads(folder, primary, stages.metas[sid], cache):
            rel = _mirror_path(folder, key, stage=sid)
            if rel is None:
                absolute = Path(os.path.expandvars(key))
                entries[str(absolute)] = (absolute, absolute)
            elif rel in reused_params:
                continue
            elif rel in reused:
                entries[str(rel)] = (folder / rel, reused[rel])
            elif rel not in owned_files:
                entries[str(rel)] = (folder / rel, primary / rel)
            elif (target := _linked_result(folder, rel)) is not None:
                entries[str(rel)] = (folder / rel, target)
        for key in params:
            rel = _mirror_path(folder, key, stage=sid)
            if rel is None:
                continue
            made_from_primary = changes.get(sid) or _same_yaml(folder / rel, primary / rel)
            read_from = primary / rel if made_from_primary else folder / rel
            entries[str(rel)] = (read_from, primary / rel)
        out[sid] = entries
    return out


def _linked_result(folder: Path, rel: Path) -> Path | None:
    """Where ``folder/rel`` leads when it is, or lies under, a link out of *folder*.

    A link that cannot be followed gives its own path, which has no content.
    """
    here = folder
    for part in rel.parts:
        here = here / part
        if here.is_symlink():
            try:
                target = (folder / rel).resolve()
            except (OSError, RuntimeError):  # a link that leads back to itself
                return folder / rel
            return None if target.is_relative_to(folder) and target != folder / rel else target
    return None


@dataclass(frozen=True)
class _Source:
    """Where the results of a reused stage come from."""

    name: str
    folder: Path | None = None  # the variant's folder; None when there is none to check
    problem: str | None = None
    problem_state: str = "not_run"  # the state that problem gives the stage


def _stage_sources(
    folder: Path, manifest: Mapping[str, Any], stages: StudyStages
) -> dict[str, list[_Source]]:
    """The stages whose results come from elsewhere: declared, or linked by hand."""
    out = {
        sid: [_variant_source(folder.parent / name)]
        for sid, name in (manifest.get(REUSED_STAGES_KEY) or {}).items()
        if sid in stages.metas
    }
    study = Path(manifest["primary_root"]).resolve()
    for sid in manifest["owned_stages"]:
        if sid not in stages.metas:
            continue
        written = _stage_store_keys(stages.metas[sid]["meta"])[0]
        found: list[_Source] = []
        for key in written:
            rel = _mirror_path(folder, key, stage=sid)
            target = None if rel is None else _linked_result(folder, rel)
            if target is None:
                continue
            if target.is_relative_to(folder.parent) and not target.is_relative_to(folder):
                source = _variant_source(
                    folder.parent / target.relative_to(folder.parent).parts[0],
                    missing=not target.exists(),
                )
            elif target.is_relative_to(folder) or not target.exists():
                source = _Source("", problem="linked to results that are missing")
            elif target.is_relative_to(study):
                source = _Source("the primary run")
            else:
                source = _Source(
                    "outside the study",
                    problem="linked to results outside the study",
                    problem_state="saved",
                )
            if source not in found:
                found.append(source)
        if found:
            out[sid] = found
    return out


def _variant_source(folder: Path, *, missing: bool = False) -> _Source:
    if missing or not (folder / VARIANT_FILENAME).is_file():
        return _Source(folder.name, problem=f"the results linked from {folder.name} are missing")
    return _Source(folder.name, folder)


def _variant_context(folder: str | Path) -> tuple[Path, dict[str, Any], StudyStages]:
    root = Path(folder).expanduser().resolve()
    manifest = read_variant_manifest(root)
    if manifest is None:
        raise VariantError(f"{root} is not a variant folder (no {VARIANT_FILENAME})")
    return root, manifest, load_study_stages(root)


def stage_input_hashes(folder: str | Path, stage_id: str) -> dict[str, str | None]:
    """Hashes of the shared inputs *stage_id* reads in the variant folder, as read now."""
    root, manifest, stages = _variant_context(folder)
    entries = _shared_inputs(root, manifest, stages, only=stage_id).get(stage_id)
    if entries is None:
        raise VariantError(f"{stage_id} is not one of the variant's own stages")
    return {key: _content_hash(read) for key, (read, _) in entries.items()}


def _changed_inputs(
    folder: Path,
    record: Mapping[str, Any],
    hashes: Mapping[str, str | None],
    entries: Mapping[str, tuple[Path, Path]],
    cache: FileCache | None = None,
) -> tuple[list[str], set[str]]:
    """Inputs in *hashes* that differ from those *record* was made with.

    Also gives those of them that are listed only because referia cannot tell.

    A record may lack an input the stage reads: those made before inherited
    stores were tracked do. Such an input counts as changed only when the
    primary file was modified after the recorded run started, so that an old
    record does not ask for a costly rerun by itself.
    """
    recorded = record.get("inputs") or {}
    missing = [entries[key][1] for key in hashes if key not in recorded]
    modified_since = _modified_since_run(
        missing, folder, str(record.get("run_id") or ""), cache
    )
    changed = []
    unknown = set()
    for key, value in hashes.items():
        if key in recorded:
            if recorded[key] != value:
                changed.append(key)
            continue
        modified = modified_since[entries[key][1]]
        if modified is None:
            unknown.add(key)
        if modified is not False:
            changed.append(key)
    return sorted(changed) + sorted(k for k in recorded if k not in hashes), unknown


def _modified_since_run(
    paths: Sequence[Path], folder: Path, run_id: str, cache: FileCache | None = None
) -> dict[Path, bool | None]:
    """Whether each path changed after the run started; ``None`` when that is not known."""
    from referia.assess.run_record import run_summary_path

    if not paths:
        return {}
    summary = run_summary_path(folder, run_id)
    started = cache.get(summary, _run_started) if cache else _run_started(summary)
    out: dict[Path, bool | None] = {}
    for path in paths:
        if not path.exists():
            out[path] = False
        else:
            out[path] = None if started is None else path.stat().st_mtime > started
    return out


def _run_started(path: Path) -> float | None:
    """When the run summarised in *path* started, or ``None`` if it does not say."""
    try:
        started = str(yaml.safe_load(path.read_text(encoding="utf-8"))["started_at"])
        return datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return None


def _changed_code(
    folder: Path,
    manifest: Mapping[str, Any],
    stage: Mapping[str, Any],
    record: Mapping[str, Any],
    seen: _Seen,
) -> tuple[list[str], set[str]]:
    """The study's own source files that changed since *record* was made.

    Also gives those of them that are listed only because referia cannot tell.

    A record holds the files its run used. They need no search, because the
    files that a function depends on only change when one of them does. Records
    made before code was tracked hold none. The files are then found from the
    functions the stage names, and count as changed only when modified after the
    recorded run started, as for inputs.
    """
    from vongole.evidence.study import read_study_source, study_sources

    primary = Path(manifest["primary_root"]).resolve()

    def read(path: Path) -> Any:
        return seen.cache.get(path, read_study_source)

    recorded = record.get("code")
    if recorded:
        return [
            key for key, sha256 in recorded.items()
            if not (primary / key).is_file() or read(primary / key).sha256 != sha256
        ], set()
    if primary not in seen.code:
        seen.code[primary] = {
            name: study_sources(path, primary, read=read)
            for name, path in declared_candidates(primary, read).items()
        }
    code = seen.code[primary]
    if not code:
        return [], set()
    names = _resolved_stage(folder, Path(manifest["primary_root"]), stage, seen.cache)[1]
    used = {name: code[name] for name in names if name in code}
    files = {primary / key: key for key in all_files(used)}
    modified = _modified_since_run(
        list(files), folder, str(record.get("run_id") or ""), seen.cache
    )
    return (
        [key for path, key in files.items() if modified[path] is not False],
        {key for path, key in files.items() if modified[path] is None},
    )


def _write_manifest(root: Path, manifest: Mapping[str, Any]) -> None:
    path = root / VARIANT_FILENAME
    tmp = path.with_suffix(".yml.tmp")
    tmp.write_text(yaml.safe_dump(dict(manifest), sort_keys=False), encoding="utf-8")
    os.replace(tmp, path)


def record_stage_inputs(
    folder: str | Path,
    stage_id: str,
    run_id: str,
    hashes: Mapping[str, str | None],
    *,
    refreshed: bool,
    recomputed: bool = True,
    code: Mapping[str, str] | None = None,
) -> bool:
    """Record that *stage_id* ran on inputs with *hashes*; return whether it is now current.

    A stage whose inputs or settings changed since its last record (or whose
    upstream stage reran) only becomes current when every row was recomputed, i.e.
    when *refreshed*; otherwise its filled rows still hold the old results
    and the record is left as it is. Recording a stage marks its owned
    descendants as needing a rerun, unless every row was already filled
    (*recomputed* is false) and its output is therefore what they read before.

    *code* holds the digests of the study's own source files that the run used.
    A change to them counts like a change to an input. If one changed during the
    run, the stage is recorded with the version that ran, and is not current.
    """
    seen = _Seen()
    code = dict(code or {})
    root, manifest, stages = _variant_context(folder)
    records = dict(manifest.get(STAGE_INPUTS_KEY) or {})
    needs = list(manifest.get(NEEDS_REFRESH_KEY) or [])
    if stage_id in needs and not refreshed:
        return False
    previous = records.get(stage_id)
    if previous is not None and not refreshed:
        entries = _shared_inputs(root, manifest, stages, only=stage_id)[stage_id]
        if previous.get("stale") or _changed_inputs(root, previous, hashes, entries)[0]:
            return False
        before = previous.get("code") or {}
        if any(before.get(key, sha256) != sha256 for key, sha256 in code.items()):
            return False
        if _changed_code(root, manifest, stages.metas[stage_id], previous, seen)[0]:
            return False
        code = {**before, **code}  # rows that were already filled were made with these
    records[stage_id] = {"run_id": run_id, "inputs": dict(hashes)}
    if code:
        records[stage_id]["code"] = code
    owned = set(manifest["owned_stages"])
    output_changed = recomputed or previous is None
    for sid in stages.descendants(stage_id) & owned:
        if output_changed and sid in records:
            records[sid] = {**records[sid], "stale": f"{stage_id} reran in {run_id}"}
    manifest[STAGE_INPUTS_KEY] = records
    manifest[NEEDS_REFRESH_KEY] = [sid for sid in needs if sid != stage_id]
    if not manifest[NEEDS_REFRESH_KEY]:
        del manifest[NEEDS_REFRESH_KEY]
    _write_manifest(root, manifest)
    return not code or not _changed_code(
        root, manifest, stages.metas[stage_id], records[stage_id], seen
    )[0]


def variant_freshness(folder: str | Path) -> dict[str, Any]:
    """Whether a variant folder's results are current with its primary study.

    Returns ``status`` (one of :data:`VARIANT_FRESHNESS`), ``changed`` (shared
    inputs whose primary content differs from what the run read, plus
    ``"<stage>: not run"``, ``"<stage>: <upstream> reran"`` and
    ``"<stage>: has results from earlier settings; ..."`` entries),
    ``stale_stages``, ``rerun_from`` (the earliest stale owned stage) and
    ``reused`` (``{stage: variant its results come from}``).

    A reused stage is judged by the variant that ran it, and only that part of
    the variant matters. When it is out of date, so are the stages here that
    follow it.
    """
    fresh = _freshness(folder, _Seen())
    return {key: value for key, value in fresh.items() if key != "stages"}


def variant_stage_states(
    folders: Sequence[Path], cache: FileCache
) -> dict[Path, dict[str, dict[str, Any]] | VariantError]:
    """The state of each stage that is a variant's own or reused, for each folder.

    Gives ``{folder: {stage: {"state", "reasons", "source"}}}``, with the
    states of CIP-0045 that follow from inputs and settings: ``current``,
    ``out_of_date``, ``upstream_out_of_date``, ``not_run``, ``reused`` and
    ``saved``. Stages shared with the primary run are left out. A folder that
    cannot be read has its error instead.
    """
    seen = _Seen(cache=cache)
    out: dict[Path, dict[str, dict[str, Any]] | VariantError] = {}
    for folder in folders:
        try:
            out[folder] = _freshness(folder, seen)["stages"]
        except (VariantError, OSError, yaml.YAMLError) as exc:
            out[folder] = exc if isinstance(exc, VariantError) else VariantError(str(exc))
    return out


def stage_result_paths(root: Path, stages: StudyStages, stage_id: str) -> list[Path]:
    """The stores a stage writes, as they are found under *root*."""
    keys = _stage_store_keys(stages.metas[stage_id]["meta"])[0]
    out = []
    for key in keys:
        rel = _mirror_path(root, key, stage=stage_id)
        out.append(Path(os.path.expandvars(key)) if rel is None else root / rel)
    return out


@dataclass
class _Seen:
    """What has been worked out so far, so that it is done once in a listing."""

    hashes: dict[Path, str | None] = dc_field(default_factory=dict)
    results: dict[Path, dict[str, Any] | None] = dc_field(default_factory=dict)  # None: started
    # {study: {candidate: {file: digest}}}, for records that do not hold their code
    code: dict[Path, dict[str, dict[str, str]]] = dc_field(default_factory=dict)
    cache: FileCache = dc_field(default_factory=FileCache)


def _freshness(folder: str | Path, seen: _Seen) -> dict[str, Any]:
    root = Path(folder).expanduser().resolve()
    done = seen.results.get(root)
    if done is None:
        seen.results[root] = None
        done = seen.results[root] = _work_out_freshness(root, seen)
    return done


def _reuse_notes(
    sid: str,
    sources: Sequence[_Source],
    manifest: Mapping[str, Any],
    stages: StudyStages,
    seen: _Seen,
) -> list[tuple[str, str]]:
    """Why the results reused for *sid* cannot be relied on; empty when they can.

    Each is the state it gives the stage, and the reason. ``reused`` means that
    the fault is in the other variant.
    """
    upstream = stages.ancestors(sid) | {sid}
    notes = []
    for source in sources:
        if source.problem is not None:
            notes.append((source.problem_state, source.problem))
            continue
        try:
            built = {} if source.folder is None else read_variant_manifest(source.folder) or {}
            settings = built.get("set") or {}
            if upstream & _stages_with_new_settings(stages, manifest.get("set") or {}, settings):
                notes.append(("out_of_date", f"settings differ from those of {source.name}"))
            if source.folder is None:
                continue
            real = source.folder.resolve()
            if real in seen.results and seen.results[real] is None:
                notes.append(("saved", f"{source.name} reuses this variant in turn"))
                continue
            if upstream & set(_freshness(real, seen)["stale_stages"]):
                notes.append(("reused", f"out of date in {source.name}"))
        except (VariantError, OSError, yaml.YAMLError):
            notes.append(("saved", f"the state of {source.name} cannot be read"))
    return notes


def _input_label(key: str, path: Path, folder: Path) -> str:
    """*key*, naming the variant it is reused from if there is one."""
    if path.is_relative_to(folder.parent) and not path.is_relative_to(folder):
        return f"{key} (reused from {path.relative_to(folder.parent).parts[0]})"
    return key


def _work_out_freshness(folder: Path, seen: _Seen) -> dict[str, Any]:
    root, manifest, stages = _variant_context(folder)
    records = manifest.get(STAGE_INPUTS_KEY) or {}
    marked = primary_only_stages(stages)
    owned = [s for s in manifest["owned_stages"] if s in stages.metas]
    # A manifest built before a stage was marked primary-only still lists it.
    # Rebuilding the folder drops it; until then the variant is out of date.
    retired = [s for s in owned if s in marked]
    sources = _stage_sources(root, manifest, stages)
    owned = [s for s in owned if s not in marked and s not in sources]
    reused = {sid: ", ".join(s.name for s in found if s.name) for sid, found in sources.items()}
    states: dict[str, dict[str, Any]] = {}

    def note(sid: str, state: str, reasons: Sequence[str] = ()) -> None:
        states[sid] = {"state": state, "reasons": list(reasons), "source": reused.get(sid)}

    upstream_notes: list[str] = []
    follows_stale: set[str] = set()
    for sid in stages.order:
        if sid not in sources:
            continue
        notes = _reuse_notes(sid, sources[sid], manifest, stages, seen)
        given = {state for state, _ in notes}
        note(
            sid,
            next((s for s in ("not_run", "out_of_date", "saved") if s in given), "reused"),
            [reason for _, reason in notes],
        )
        if notes:
            upstream_notes += [f"{sid}: {reason}" for _, reason in notes]
            follows_stale |= stages.descendants(sid)
    # A stage left to the primary run although the variant changes it: the folder
    # was built before every changed stage was owned, or the primary's value,
    # which was the same, has changed since. Rebuilding the folder corrects it.
    handled = set(manifest["owned_stages"]) | set(sources) | marked
    not_applied = _changed_stages(stages, manifest.get("set") or {}) - handled
    for sid in stages.order:
        if sid in not_applied:
            upstream_notes.append(
                f"{sid}: its settings were not applied; rebuild the variant folder"
            )
            follows_stale |= stages.descendants(sid)
            note(sid, "out_of_date", ["its settings were not applied; rebuild the variant folder"])
    refresh_notes = {
        sid: f"{sid}: has results from earlier settings; rerun with --refresh"
        for sid in owned if sid in (manifest.get(NEEDS_REFRESH_KEY) or [])
    }
    for sid in owned:
        if not _has_results(root, stages, sid):
            note(sid, "not_run")
        elif sid in refresh_notes:
            note(sid, "out_of_date", ["has results from earlier settings; rerun with --refresh"])
        elif sid not in records:
            note(sid, "saved", ["there is no record of what this was made from"])
    if not any(sid in records for sid in owned):
        _add_upstream_states(states, owned, stages, note)
        return {"status": "not_run", "changed": upstream_notes + list(refresh_notes.values()),
                "stale_stages": list(owned),
                "rerun_from": owned[0] if owned else None,
                "reused": reused,
                "stages": states}
    inputs = _shared_inputs(root, manifest, stages, cache=seen.cache)
    hashed = seen.hashes  # several stages, and variants, read the same file
    changed: list[str] = list(upstream_notes)
    stale: list[str] = []
    for sid in owned:
        record = records.get(sid)
        if record is None:
            changed.append(refresh_notes.get(sid, f"{sid}: not run"))
            stale.append(sid)
            continue
        if record.get("stale"):
            changed.append(f"{sid}: {record['stale']}")
            stale.append(sid)
        elif sid in follows_stale:
            stale.append(sid)
        entries = inputs.get(sid, {})
        now = {}
        for key, (_, path) in entries.items():
            if path not in hashed:
                hashed[path] = _content_hash(path, seen.cache)
            now[key] = hashed[path]
        moved, unknown = _changed_inputs(root, record, now, entries, seen.cache)
        code_moved, code_unknown = _changed_code(
            root, manifest, stages.metas[sid], record, seen
        )
        moved, unknown = moved + code_moved, unknown | code_unknown
        reasons = [str(record["stale"])] if record.get("stale") else []
        unsure = []
        for key in moved:
            label = _input_label(key, entries[key][1], root) if key in entries else key
            if label not in changed:
                changed.append(label)
            if key in unknown:
                unsure.append(f"cannot tell whether {label} has changed since this was made")
            else:
                reasons.append(f"{label} has changed")
        if sid not in states:
            if reasons:
                note(sid, "out_of_date", reasons + unsure)
            else:
                note(sid, "saved" if unsure else "current", unsure)
        if moved and sid not in stale:
            stale.append(sid)
    for sid in retired:
        changed.append(f"{sid}: now primary-only; rebuild the variant folder")
    _add_upstream_states(states, owned, stages, note)
    if not_applied:
        stale = [sid for sid in stages.order if sid in not_applied or sid in stale]
    return {
        "status": "out_of_date" if stale or retired or upstream_notes else "current",
        "changed": changed,
        "stale_stages": stale,
        "rerun_from": stale[0] if stale else None,
        "reused": reused,
        "stages": states,
    }


def _has_results(folder: Path, stages: StudyStages, sid: str) -> bool:
    return all(path.exists() for path in stage_result_paths(folder, stages, sid))


def _add_upstream_states(
    states: Mapping[str, Mapping[str, Any]],
    owned: Sequence[str],
    stages: StudyStages,
    note: Callable[..., None],
) -> None:
    """Correct the stages that look right by themselves, but follow one that is not."""
    for sid in stages.order:
        if sid not in owned or states[sid]["state"] not in ("current", "saved"):
            continue
        before = [s for s in stages.order if s in states and s in stages.ancestors(sid)]
        wrong = [
            s for s in before
            if states[s]["state"] in ("not_run", "out_of_date")
            or (states[s]["state"] == "reused" and states[s]["reasons"])
        ]
        unsure = [s for s in before if states[s]["state"] == "saved"]
        if wrong:
            verb = "is" if len(wrong) == 1 else "are"
            note(sid, "upstream_out_of_date", [
                f"may need to be rerun, because {', '.join(wrong)} {verb} out of date"
            ])
        elif unsure and states[sid]["state"] == "current":
            verb = "is" if len(unsure) == 1 else "are"
            note(sid, "saved", [f"cannot tell whether {', '.join(unsure)} {verb} current"])


def variant_status(
    study_root: str | Path, name: str, *, variants_file: str | Path = DEFAULT_VARIANTS_FILE
) -> str:
    """``"current"``, ``"out_of_date"`` or ``"not_run"`` for the variant *name*."""
    folder = variant_folder(study_root, name)
    if not (folder / VARIANT_FILENAME).is_file():
        return "not_run"
    entry = next(e for e in variant_statuses(study_root, variants_file=variants_file)
                 if e["name"] == name)
    return entry["status"]
