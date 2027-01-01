"""Snapshots of a study's stores before a run overwrites them (CIP-0030 Part 2).

A snapshot is a folder under ``<study root>/_snapshots/`` holding real
copies of each stage's markdown, its saved ``output``/``pack`` stores and
its row records, at their study-relative paths, with a ``snapshot.yml``
listing every file and its sha256. A file identical to one an earlier
snapshot already stores is listed with ``stored_in`` naming that snapshot
and is not copied again.

Caches are left out unless the stage lists them::

    snapshot:
      include:
        - _cache/embeddings.parquet

``execute_run`` takes an automatic snapshot before each run. The newest
:data:`KEEP_AUTOMATIC` automatic snapshots are kept; named snapshots are
only removed by hand.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from referia.assess.compute.pipeline import (
    WRITE_STORE_ROLES,
    _iter_role_stores,
    _load_referia_stage_metas,
)
from referia.assess.row_records import stage_records_path

log = logging.getLogger(__name__)

SNAPSHOTS_DIRNAME = "_snapshots"
SNAPSHOT_FILENAME = "snapshot.yml"
KEEP_AUTOMATIC = 5
# Free space kept beyond the bytes a snapshot copies.
DISK_MARGIN = 1.1

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

__all__ = [
    "KEEP_AUTOMATIC",
    "SnapshotError",
    "SnapshotResult",
    "create_snapshot",
    "diff_snapshot",
    "git_ignores",
    "list_snapshots",
    "prune_snapshots",
    "read_snapshot",
    "restore_snapshot",
    "snapshot_before_run",
    "snapshot_stage_files",
    "snapshot_stages",
    "snapshots_dir",
]


class SnapshotError(RuntimeError):
    """Raised when a snapshot cannot be taken, read or restored."""


@dataclass
class SnapshotResult:
    name: str
    path: Path
    n_files: int = 0
    n_copied: int = 0
    bytes_copied: int = 0
    missing: list[str] = dc_field(default_factory=list)


def snapshots_dir(study_root: str | Path) -> Path:
    return Path(study_root).expanduser().resolve() / SNAPSHOTS_DIRNAME


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rel(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _expand(root: Path, base: Path, paths: Iterable[str]) -> tuple[list[str], list[str]]:
    """Study-relative files under each of *paths* (walking directories), and absent paths."""
    files: list[str] = []
    missing: list[str] = []
    for raw in paths:
        target = base / os.path.expandvars(str(raw))
        rel = _rel(root, target)
        if rel is None:
            log.warning("snapshot skips %s: it is outside the study root", target)
            continue
        if rel == SNAPSHOTS_DIRNAME or rel.startswith(SNAPSHOTS_DIRNAME + "/"):
            continue
        if target.is_dir():
            inside = (_rel(root, p) for p in sorted(target.rglob("*")) if p.is_file())
            files.extend(r for r in inside if r is not None)
        elif target.is_file():
            files.append(rel)
        else:
            missing.append(rel)
    return files, missing


def _snapshot_includes(meta: Mapping[str, Any]) -> list[str]:
    raw = meta.get("snapshot")
    if not isinstance(raw, Mapping):
        return []
    include = raw.get("include")
    if isinstance(include, str):
        return [include]
    if isinstance(include, list):
        return [str(x) for x in include if str(x).strip()]
    return []


def snapshot_stage_files(
    study_root: str | Path, stage_id: str, stage_path: str | Path, meta: Mapping[str, Any]
) -> dict[str, list[str]]:
    """``{"files": [...], "missing": [...]}`` a snapshot of this stage holds.

    Returns empty lists when none of the stage's output stores exist yet:
    there is nothing for a run to overwrite.
    """
    root = Path(study_root).expanduser().resolve()
    base = Path(stage_path).parent
    stores = sorted({key for _role, key in _iter_role_stores(meta, WRITE_STORE_ROLES)})
    store_files, store_missing = _expand(root, base, stores)
    if not store_files:
        return {"files": [], "missing": []}
    files = [_rel(root, Path(stage_path))] + store_files
    extra, extra_missing = _expand(root, base, _snapshot_includes(meta))
    files += extra
    records = stage_records_path(root, stage_id)
    rel_records = _rel(root, records)
    if rel_records is not None:
        if records.is_file():
            files.append(rel_records)
        else:
            store_missing.append(rel_records)
    unique = list(dict.fromkeys(f for f in files if f))
    return {"files": unique, "missing": sorted(set(store_missing + extra_missing) - set(unique))}


def git_ignores(root: Path, relpath: str) -> bool | None:
    """Whether git ignores *relpath* under *root*.

    ``None`` means git cannot say: it is missing, or *root* is not inside a
    git work tree. Callers treat that as nothing to refuse.
    """
    try:
        inside = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return None
    ignored = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", relpath],
        capture_output=True,
        timeout=10,
    )
    return ignored.returncode == 0


def _check_git_ignored(root: Path) -> None:
    """Refuse when *root* is in a git work tree that does not ignore ``_snapshots/``."""
    probe = f"{SNAPSHOTS_DIRNAME}/{SNAPSHOT_FILENAME}"
    if git_ignores(root, probe) is False:
        raise SnapshotError(
            f"{SNAPSHOTS_DIRNAME}/ is not ignored by git in {root}; snapshots hold "
            f"study text, so add '{SNAPSHOTS_DIRNAME}/' to .gitignore "
            "(or pass --no-snapshot to run without one)"
        )


def read_snapshot(study_root: str | Path, name: str) -> dict[str, Any]:
    path = snapshots_dir(study_root) / name / SNAPSHOT_FILENAME
    if not _NAME_RE.match(name) or not path.is_file():
        raise SnapshotError(f"no snapshot named {name!r}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise SnapshotError(f"{path} is not a snapshot description")
    data.setdefault("name", name)
    return data


def _write_snapshot_yml(folder: Path, data: Mapping[str, Any]) -> None:
    tmp = folder / (SNAPSHOT_FILENAME + ".tmp")
    tmp.write_text(yaml.safe_dump(dict(data), sort_keys=False), encoding="utf-8")
    os.replace(tmp, folder / SNAPSHOT_FILENAME)


def list_snapshots(study_root: str | Path) -> list[dict[str, Any]]:
    """Every readable snapshot under the study root, oldest first."""
    base = snapshots_dir(study_root)
    out: list[dict[str, Any]] = []
    if not base.is_dir():
        return out
    for folder in base.iterdir():
        if not (folder / SNAPSHOT_FILENAME).is_file():
            continue
        try:
            out.append(read_snapshot(study_root, folder.name))
        except (SnapshotError, yaml.YAMLError) as exc:
            log.warning("skipping unreadable snapshot %s: %s", folder, exc)
    out.sort(key=lambda s: (str(s.get("created") or ""), s["name"]))
    return out


def _stored_hashes(snapshots: Sequence[Mapping[str, Any]], base: Path) -> dict[str, tuple[str, str]]:
    """sha256 -> (snapshot name, path) for every file a snapshot holds itself."""
    out: dict[str, tuple[str, str]] = {}
    for snap in snapshots:
        for entry in snap.get("files") or []:
            if entry.get("stored_in") != snap["name"]:
                continue
            if (base / snap["name"] / entry["path"]).is_file():
                out.setdefault(entry["sha256"], (snap["name"], entry["path"]))
    return out


def _new_name(base: Path, reason: str, now: datetime) -> str:
    stem = f"{now.strftime('%Y-%m-%dT%H%M%S')}-{reason}"
    name, n = stem, 2
    while (base / name).exists() or (base / f"{name}.partial").exists():
        name, n = f"{stem}-{n}", n + 1
    return name


def _reason_slug(reason: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", reason).strip("-.")
    return slug or "snapshot"


def create_snapshot(
    study_root: str | Path,
    stage_files: Mapping[str, Mapping[str, Sequence[str]]],
    *,
    name: str | None = None,
    reason: str = "manual",
    run_id: str | None = None,
    prune: bool = True,
    keep: Sequence[str] = (),
) -> SnapshotResult | None:
    """Copy *stage_files* (``{stage: {"files": [...], "missing": [...]}}``).

    With *name* the snapshot is named and never pruned; without it the
    snapshot is automatic and named ``<UTC time>-<reason>``. Returns
    ``None`` when no stage has a file to keep. Raises
    :class:`SnapshotError` before copying when ``_snapshots/`` is not
    ignored by git or the disk lacks room.
    """
    root = Path(study_root).expanduser().resolve()
    entries = [
        (sid, rel) for sid, spec in stage_files.items() for rel in spec.get("files") or []
    ]
    if not entries:
        return None
    if name is not None and not _NAME_RE.match(name):
        raise SnapshotError(
            f"snapshot name {name!r} must start with a letter or digit and use only "
            "letters, digits, '.', '_' and '-'"
        )
    _check_git_ignored(root)
    base = snapshots_dir(root)
    if name is not None and (base / name).exists():
        raise SnapshotError(f"a snapshot named {name!r} already exists")

    existing = list_snapshots(root)
    stored = _stored_hashes(existing, base)
    now = datetime.now(timezone.utc)
    snap_name = name or _new_name(base, _reason_slug(reason), now)

    planned: list[dict[str, Any]] = []
    to_copy = 0
    for sid, rel in entries:
        src = root / rel
        if not src.is_file():
            continue
        sha = _sha256(src)
        entry = {"path": rel, "stage": sid, "sha256": sha, "size": src.stat().st_size}
        if sha in stored:
            entry["stored_in"], held_at = stored[sha]
            if held_at != rel:
                entry["stored_path"] = held_at
        else:
            entry["stored_in"] = snap_name
            to_copy += entry["size"]
        planned.append(entry)

    base.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(base).free
    if to_copy * DISK_MARGIN > free:
        raise SnapshotError(
            f"not enough disk space for a snapshot: {to_copy} bytes to copy, "
            f"{free} free (pass --no-snapshot to run without one)"
        )

    partial = base / f"{snap_name}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    result = SnapshotResult(name=snap_name, path=base / snap_name)
    try:
        for entry in planned:
            result.n_files += 1
            if entry["stored_in"] != snap_name:
                continue
            dest = partial / entry["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            # A real copy: a store rewritten in place must not change the snapshot.
            shutil.copy2(root / entry["path"], dest)
            result.n_copied += 1
            result.bytes_copied += entry["size"]
        missing = [
            {"path": rel, "stage": sid}
            for sid, spec in stage_files.items()
            for rel in spec.get("missing") or []
        ]
        result.missing = [m["path"] for m in missing]
        _write_snapshot_yml(
            partial,
            {
                "name": snap_name,
                "kind": "named" if name is not None else "automatic",
                "reason": reason,
                "created": now.isoformat(),
                "run_id": run_id,
                "stages": list(stage_files),
                "files": planned,
                "missing": missing,
            },
        )
        os.replace(partial, result.path)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    if prune:
        prune_snapshots(root, keep=[snap_name, *keep])
    return result


def prune_snapshots(
    study_root: str | Path, *, keep_automatic: int = KEEP_AUTOMATIC, keep: Sequence[str] = ()
) -> list[str]:
    """Delete automatic snapshots beyond the newest *keep_automatic*.

    A file that a remaining snapshot lists as stored in a deleted one is
    moved into that remaining snapshot first. Returns the deleted names.
    """
    base = snapshots_dir(study_root)
    snaps = list_snapshots(study_root)
    automatic = [s for s in snaps if s.get("kind") == "automatic"]
    doomed = [
        s for s in automatic[: max(0, len(automatic) - keep_automatic)]
        if s["name"] not in set(keep)
    ]
    deleted: list[str] = []
    for snap in doomed:
        old = snap["name"]
        survivors = [s for s in snaps if s["name"] != old and s["name"] not in deleted]
        for entry in snap.get("files") or []:
            if entry.get("stored_in") != old:
                continue
            users = [
                (s, e)
                for s in survivors
                for e in s.get("files") or []
                if e.get("stored_in") == old and e.get("sha256") == entry["sha256"]
            ]
            if not users:
                continue
            heir, heir_entry = users[0]
            dest = base / heir["name"] / heir_entry["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(base / old / entry["path"]), str(dest))
            for _s, e in users:
                e["stored_in"] = heir["name"]
                if e["path"] == heir_entry["path"]:
                    e.pop("stored_path", None)
                else:
                    e["stored_path"] = heir_entry["path"]
            for s in {id(s): s for s, _e in users}.values():
                _write_snapshot_yml(base / s["name"], s)
        shutil.rmtree(base / old)
        deleted.append(old)
    return deleted


def _stored_file(base: Path, entry: Mapping[str, Any]) -> Path:
    return base / str(entry.get("stored_in")) / str(entry.get("stored_path") or entry["path"])


def restore_snapshot(
    study_root: str | Path,
    name: str,
    *,
    snapshot_first: bool = True,
    entry_point: str = "cli",
) -> dict[str, Any]:
    """Put the files of snapshot *name* back, holding the run lock.

    The current state of the same files is snapshotted first (reason
    ``before-restore-<name>``). Files the snapshot lists as missing are
    removed. Each copied file is checked against its recorded sha256.
    """
    from referia.assess.runner import acquire_run_lock

    root = Path(study_root).expanduser().resolve()
    snap = read_snapshot(root, name)
    base = snapshots_dir(root)
    files = list(snap.get("files") or [])
    for entry in files:
        if not _stored_file(base, entry).is_file():
            raise SnapshotError(
                f"snapshot {name!r} is incomplete: {entry['path']} is not in "
                f"{entry.get('stored_in')!r}"
            )
    lock = acquire_run_lock(root, stages=list(snap.get("stages") or []), entry_point=entry_point)
    before: SnapshotResult | None = None
    try:
        if snapshot_first:
            current: dict[str, dict[str, list[str]]] = {}
            for entry in files:
                current.setdefault(entry["stage"], {"files": [], "missing": []})["files"].append(
                    entry["path"]
                )
            for item in snap.get("missing") or []:
                current.setdefault(item["stage"], {"files": [], "missing": []})["files"].append(
                    item["path"]
                )
            before = create_snapshot(
                root,
                current,
                reason=f"before-restore-{name}",
                run_id=lock.run_id,
                prune=False,
            )
        restored: list[str] = []
        for entry in files:
            dest = root / entry["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".restore-tmp")
            shutil.copy2(_stored_file(base, entry), tmp)
            if _sha256(tmp) != entry["sha256"]:
                tmp.unlink()
                raise SnapshotError(f"{entry['path']} in snapshot {name!r} does not match its hash")
            os.replace(tmp, dest)
            restored.append(entry["path"])
        removed: list[str] = []
        for item in snap.get("missing") or []:
            target = root / item["path"]
            if target.is_file():
                target.unlink()
                removed.append(item["path"])
            elif target.is_dir():
                shutil.rmtree(target)
                removed.append(item["path"])
    except BaseException as exc:
        lock.release(state="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    lock.release(state="completed")
    prune_snapshots(root, keep=[name] + ([before.name] if before else []))
    return {
        "name": name,
        "restored": restored,
        "removed": removed,
        "before": before.name if before else None,
    }


def _flatten(node: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        for key, value in node.items():
            out.update(_flatten(value, f"{prefix}.{key}" if prefix else str(key)))
        return out
    if isinstance(node, list) and node:
        out = {}
        for i, value in enumerate(node):
            out.update(_flatten(value, f"{prefix}.{i}" if prefix else str(i)))
        return out
    return {prefix: node}


def _frontmatter(path: Path) -> dict[str, Any] | None:
    import frontmatter

    try:
        return dict(frontmatter.load(path))
    except Exception:
        return None


def _row_count(path: Path) -> int | None:
    from referia.assess.stage_checks import read_check_store

    try:
        return int(len(read_check_store(path)))
    except Exception:
        return None


def _check_value(path: Path, check) -> tuple[Any, str | None]:
    from referia.assess.stage_checks import measure_value, read_check_store

    try:
        return measure_value(read_check_store(path), check), None
    except Exception as exc:
        return None, str(exc)


def diff_snapshot(study_root: str | Path, name: str) -> dict[str, Any]:
    """Compare snapshot *name* with the study now.

    For each stage: per file whether it changed and row counts then and now,
    the frontmatter keys whose values differ, and the value of each check
    the stage declares, measured on the snapshot's store and on the current one.
    """
    from referia.assess.stage_checks import CheckSpecError, parse_checks, store_path

    root = Path(study_root).expanduser().resolve()
    snap = read_snapshot(root, name)
    base = snapshots_dir(root)
    metas = {m["id"]: m for m in _load_referia_stage_metas(root)}
    by_stage: dict[str, list[Mapping[str, Any]]] = {}
    for entry in snap.get("files") or []:
        by_stage.setdefault(entry["stage"], []).append(entry)

    stages: list[dict[str, Any]] = []
    for sid in snap.get("stages") or list(by_stage):
        entries = by_stage.get(sid, [])
        files_out: list[dict[str, Any]] = []
        params_out: list[dict[str, Any]] = []
        then_meta: dict[str, Any] | None = None
        for entry in entries:
            then_path = _stored_file(base, entry)
            now_path = root / entry["path"]
            if now_path.is_file():
                status = "unchanged" if _sha256(now_path) == entry["sha256"] else "changed"
            else:
                status = "missing now"
            item: dict[str, Any] = {"path": entry["path"], "status": status}
            if entry["path"].endswith(".md"):
                then_meta = _frontmatter(then_path)
                now_meta = _frontmatter(now_path) if now_path.is_file() else None
                old, new = _flatten(then_meta or {}), _flatten(now_meta or {})
                for key in sorted(set(old) | set(new)):
                    if old.get(key) != new.get(key):
                        params_out.append({"key": key, "then": old.get(key), "now": new.get(key)})
            else:
                item["rows_then"] = _row_count(then_path)
                item["rows_now"] = _row_count(now_path) if now_path.is_file() else None
            files_out.append(item)

        checks_out: list[dict[str, Any]] = []
        meta = (metas.get(sid) or {}).get("meta") or then_meta or {}
        stage_path = (metas.get(sid) or {}).get("path")
        try:
            checks = parse_checks(meta.get("checks"))
        except CheckSpecError as exc:
            checks = []
            checks_out.append({"name": None, "error": str(exc)})
        stage_dir = Path(stage_path).parent if stage_path else root
        stored = {e["path"]: e for e in entries}
        for check in checks:
            now_file = store_path(stage_dir, check.store)
            rel = _rel(root, now_file)
            now_value, now_err = _check_value(now_file, check)
            if rel in stored:
                then_value, then_err = _check_value(_stored_file(base, stored[rel]), check)
            else:
                then_value, then_err = None, "store not in snapshot"
            entry_out = {"name": check.name, "then": then_value, "now": now_value}
            if then_err:
                entry_out["then_error"] = then_err
            if now_err:
                entry_out["now_error"] = now_err
            checks_out.append(entry_out)
        stages.append({"id": sid, "files": files_out, "parameters": params_out, "checks": checks_out})
    return {
        "name": snap["name"],
        "created": snap.get("created"),
        "kind": snap.get("kind"),
        "reason": snap.get("reason"),
        "stages": stages,
    }


def snapshot_before_run(plan, run_id: str) -> SnapshotResult | None:
    """Automatic snapshot of the run stages of *plan* that already have output."""
    metas = {m["id"]: m for m in _load_referia_stage_metas(plan.root)}
    stage_files: dict[str, dict[str, list[str]]] = {}
    for stage in plan.run_stages:
        meta = (metas.get(stage.id) or {}).get("meta") or {}
        spec = snapshot_stage_files(plan.root, stage.id, stage.path, meta)
        if spec["files"]:
            stage_files[stage.id] = spec
    reason = "before-refresh" if plan.refresh else "before-run"
    return create_snapshot(plan.root, stage_files, reason=reason, run_id=run_id)


def snapshot_stages(
    study_root: str | Path, stage_ids: Sequence[str] | None = None
) -> dict[str, dict[str, list[str]]]:
    """Files a snapshot of *stage_ids* (default every stage) would hold."""
    root = Path(study_root).expanduser().resolve()
    out: dict[str, dict[str, list[str]]] = {}
    for m in _load_referia_stage_metas(root):
        if stage_ids is not None and m["id"] not in stage_ids:
            continue
        spec = snapshot_stage_files(root, m["id"], m["path"], m["meta"])
        if spec["files"]:
            out[m["id"]] = spec
    return out
