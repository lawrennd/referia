"""The state of every branch and stage of a study, as plain data (CIP-0045).

:func:`pipeline_state` answers "which results are ready, and which can be
relied on?" for the primary run and each variant. :func:`pipeline_progress`
answers only "what is running?", and is cheap enough to call every few
seconds. Both read the study and write nothing: in particular, the lock of a
run that died is left where it is.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from referia.assess.file_cache import FileCache
from referia.assess.pipeline_run import missing_stage_outputs
from referia.assess.run_record import (
    SOURCE_PAGE,
    iter_run_summaries,
    run_started_key,
)
from referia.assess.runner import read_active_run_lock, read_run_status
from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    PRIMARY_NAME,
    StudyStages,
    Variant,
    VariantError,
    check_variants,
    declared_and_built,
    load_study_stages,
    owned_stages,
    primary_only_stages,
    read_variant_manifest,
    refuse_variant_study,
    reuse_sources,
    settings_changed_since_build,
    stage_result_paths,
    variant_stage_states,
)

__all__ = [
    "STATE_LABELS",
    "FileCache",
    "branch_folders",
    "pipeline_progress",
    "pipeline_state",
    "rerun_command",
]

# Every state a cell can have, in the words shown to people.
STATE_LABELS = {
    "running": "running",
    "queued": "queued",
    "not_applicable": "n/a",
    "shared": "shared",
    "failed": "failed",
    "stopped": "stopped",
    "not_run": "not run",
    "out_of_date": "out of date",
    "upstream_out_of_date": "upstream",
    "reused": "reused",
    "current": "current",
    "saved": "saved",
}


def pipeline_progress(study_root: str | Path) -> list[dict[str, Any]]:
    """Runs in progress, and runs that ended without saying so, in every branch.

    Reads only ``lock.json`` and ``status.json`` of the primary run and of
    each variant folder.
    """
    return [
        run
        for name, folder in branch_folders(study_root).items()
        for run in _progress(name, folder)
    ]


def branch_folders(study_root: str | Path) -> dict[str, Path]:
    """The folder of the primary run and of each variant that has been built."""
    root = Path(study_root).expanduser().resolve()
    folders = {PRIMARY_NAME: root}
    folders.update((name, folder) for name, _, folder in declared_and_built(root, []) if folder)
    return folders


def rerun_command(branch: Mapping[str, Any]) -> tuple[str, str] | None:
    """``("To rerun" or "To run", command)`` for a branch that needs it, or ``None``.

    The primary run never does, because referia cannot tell whether it is current.
    """
    if branch["primary"] or not branch["declared"]:
        return None
    states = {cell["state"] for cell in branch["cells"].values()}
    command = f"referia run --variant {branch['name']}"
    if "out_of_date" in states:
        return "To rerun", f"{command} --refresh"
    if "not_run" in states:
        return "To run", command
    return None


def pipeline_state(
    study_root: str | Path,
    *,
    variants_file: str | Path = DEFAULT_VARIANTS_FILE,
    cache: FileCache | None = None,
) -> dict[str, Any]:
    """Stages, branches, the state of each stage in each branch, and active runs.

    ``branches`` lists the primary run, then the variants as declared, then
    folders no longer declared. Each has ``cells``: for each stage a
    ``state`` (a key of :data:`STATE_LABELS`), ``reasons``, the ``source``
    branch of a shared or reused result with its ``source_state``,
    ``saved_at``, ``last_run``, ``progress`` and ``checks`` that did not pass.

    What is wrong with one branch is its ``problem``; what is wrong with the
    declarations is in ``problems``. Pass the same *cache* again to read only
    what has changed. Raises :class:`VariantError` for a variant folder, a
    folder without stages, or a variants file that cannot be read.
    """
    root = Path(study_root).expanduser().resolve()
    refuse_variant_study(root)
    cache = cache or FileCache()
    stages = load_study_stages(root)
    if not stages.order:
        raise VariantError(f"there are no stages in {root}")
    marked = primary_only_stages(stages)
    declared, problems = _load_declared(root, variants_file, stages)

    # Read before the results: a run that ends meanwhile then shows as running
    # once more, and not as unfinished.
    folders = declared_and_built(root, declared)
    runs = _progress(PRIMARY_NAME, root)
    for name, _, folder in folders:
        runs += _progress(name, folder) if folder else []

    judged = variant_stage_states([folder for _, _, folder in folders if folder], cache)
    branches: list[dict[str, Any]] = [{
        "name": PRIMARY_NAME, "primary": True, "declared": True, "built": True,
        "set": {}, "reuse": None, "problem": None,
        "cells": {sid: _primary_cell(root, stages, sid) for sid in stages.order},
    }]
    for name, variant, folder in folders:
        branches.append(_variant_branch(
            name, variant, folder, judged.get(folder), stages, declared, marked, not problems
        ))
    last_saved: dict[str, str] = {}
    for branch, folder in zip(branches, [root, *(f for _, _, f in folders)]):
        if folder is None:
            continue
        summaries = sorted(
            iter_run_summaries(folder, read=lambda path: cache.get(path, _read_yaml)),
            key=run_started_key,
        )
        branch_runs = [r for r in runs if r["branch"] == branch["name"]]
        for sid, cell in branch["cells"].items():
            if cell["state"] in ("not_applicable", "shared", "reused"):
                continue
            _add_last_run(cell, sid, summaries, branch_runs)
            if cell["saved_at"] and not branch["primary"]:
                last_saved[branch["name"]] = max(
                    cell["saved_at"], last_saved.get(branch["name"], "")
                )
        for run in branch_runs:
            _add_progress(branch["cells"], run)
    _note_later_branches(branches[0]["cells"], marked, last_saved)
    _fill_source_states(branches)
    return {
        "root": str(root),
        "stages": [
            {
                "id": sid,
                "path": str(Path(stages.metas[sid]["path"]).relative_to(root)),
                "primary_only": sid in marked,
                "runs": bool(stages.metas[sid]["meta"].get("execute")),
            }
            for sid in stages.order
        ],
        "edges": [
            {"from": a, "to": b}
            for a, b in dict.fromkeys((e["from"], e["to"]) for e in stages.edges)
        ],
        "branches": branches,
        "runs": runs,
        "problems": problems,
    }


def _read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _load_declared(
    root: Path, variants_file: str | Path, stages: StudyStages
) -> tuple[list[Variant], list[str]]:
    from referia.assess.variants import load_variants

    declared = load_variants(root, variants_file)
    try:
        check_variants(stages, declared)
    except VariantError as exc:
        return declared, [str(exc)]
    return declared, []


def _cell(state: str, reasons: Sequence[str] = (), source: str | None = None) -> dict[str, Any]:
    return {
        "state": state,
        "reasons": list(reasons),
        "source": source,
        "source_state": None,
        "saved_at": None,
        "last_run": None,
        "progress": None,
        "checks": [],
    }


def _primary_cell(root: Path, stages: StudyStages, sid: str) -> dict[str, Any]:
    """The primary run's inputs are not recorded, so its results are at best ``saved``."""
    meta = stages.metas[sid]["meta"]
    paths = stage_result_paths(root, stages, sid)
    if not paths:
        return _cell("not_applicable", ["this stage writes no results"])
    if missing_stage_outputs(stages.metas[sid]["path"], meta):
        return _cell("not_run")
    cell = _cell("saved")
    cell["saved_at"] = _utc(max(p.stat().st_mtime for p in paths))
    return cell


def _utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _variant_branch(
    name: str,
    variant: Variant | None,
    folder: Path | None,
    judged: Mapping[str, Any] | VariantError | None,
    stages: StudyStages,
    declared: Sequence[Variant],
    marked: set[str],
    declarations_ok: bool,
) -> dict[str, Any]:
    """One variant's branch, before anything about its runs is added."""
    problem = None
    own: dict[str, dict[str, Any]] = {}
    changed: set[str] = set()
    manifest: Mapping[str, Any] = {}
    if isinstance(judged, Exception):
        problem = str(judged)
    elif folder is not None and judged is not None:
        manifest = read_variant_manifest(folder) or {}
        own = {sid: _cell(**cell) for sid, cell in judged.items()}
        if variant is not None:
            changed = settings_changed_since_build(stages, manifest, variant)
    if not own and variant is not None:
        sources = reuse_sources(stages, variant, declared) if declarations_ok else {}
        for sid in owned_stages(stages, variant):
            own[sid] = _cell("reused", source=sources[sid]) if sid in sources else _cell("not_run")
    for sid in stages.order:
        if sid in changed:
            own[sid] = _cell("out_of_date", ["settings changed since the folder was built"])
        elif sid in own and own[sid]["state"] in ("current", "saved", "reused"):
            before = [s for s in stages.order if s in changed and s in stages.ancestors(sid)]
            if before:
                own[sid] = _cell("upstream_out_of_date", [_upstream_reason(before)])
    cells = {}
    for sid in stages.order:
        if sid in marked:
            cells[sid] = _cell("not_applicable", ["this stage runs only in the primary study"])
        elif sid in own:
            cells[sid] = own[sid]
        elif not stage_result_paths(stages.root, stages, sid):
            cells[sid] = _cell("not_applicable", ["this stage writes no results"])
        else:
            cells[sid] = _cell("shared", source=PRIMARY_NAME)
    settings = variant.set if variant is not None else manifest.get("set") or {}
    return {
        "name": name,
        "primary": False,
        "declared": variant is not None,
        "built": folder is not None,
        "set": {sid: dict(params) for sid, params in settings.items()},
        "reuse": variant.reuse if variant is not None else manifest.get("reuse"),
        "problem": problem,
        "cells": cells,
    }


def _upstream_reason(stages: Sequence[str]) -> str:
    verb = "is" if len(stages) == 1 else "are"
    return f"may need to be rerun, because {', '.join(stages)} {verb} out of date"


def _add_last_run(
    cell: dict[str, Any],
    sid: str,
    summaries: Sequence[Mapping[str, Any]],
    runs: Sequence[Mapping[str, Any]],
) -> None:
    """Add what the latest runs of the stage say to its *cell*."""
    of_stage = [
        (run, entry)
        for run in summaries
        for entry in run.get("stages") or []
        if isinstance(entry, Mapping) and entry.get("id") == sid
    ]
    if not of_stage:
        return
    saves = [run for run, entry in of_stage if entry.get("saved")]
    if saves and cell["state"] != "not_run":
        cell["saved_at"] = str(saves[-1].get("finished_at") or saves[-1].get("started_at"))
    run, entry = of_stage[-1]
    cell["last_run"] = {
        "run_id": run.get("run_id"),
        "state": run.get("state"),
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
    }
    if run.get("source") == SOURCE_PAGE:
        # These hold no lock and may cover one row, so they do not decide the state.
        if run.get("state") == "failed":
            cell["reasons"].append(f"a run from the page failed: {run.get('error')}")
        decisive = [pair for pair in of_stage if pair[0].get("source") != SOURCE_PAGE]
        if not decisive:
            return
        run, entry = decisive[-1]
    active = any(r["run_id"] == run.get("run_id") and r["state"] == "running" for r in runs)
    state, reasons, cell["checks"] = _outcome(run, entry, last=run["stages"][-1] is entry)
    if active:
        return
    if state is None:
        cell["reasons"] += reasons
    else:
        cell["state"] = state
        cell["reasons"] = reasons


def _outcome(
    run: Mapping[str, Any], entry: Mapping[str, Any], *, last: bool
) -> tuple[str | None, list[str], list[dict[str, Any]]]:
    """``failed``, ``stopped`` or ``None`` for a stage's part in a run, why, and its checks."""
    reasons: list[str] = []
    checks = [dict(c) for c in entry.get("checks") or [] if not c.get("passed")]
    blocked = False
    for check in checks:
        text = f"check {check.get('name')!r} did not pass"
        if check.get("accepted"):
            text += ", and was accepted"  # the reason given is in ``checks``
        else:
            blocked = blocked or check.get("on_fail") == "stop"
            if check.get("problems"):
                text += f": {'; '.join(str(p) for p in check['problems'])}"
        reasons.append(text)
    compute = entry.get("compute") or {}
    n_failed = sum(
        int(b.get("rows_failed") or 0) for b in [compute, *(entry.get("buttons") or [])]
    )
    if n_failed:
        reasons.append(f"{n_failed} row(s) failed")
    n_old = sum(
        int(b.get(key) or 0)
        for b in entry.get("buttons") or []
        for key in ("rows_kept", "rows_still_marked")
    )
    if n_old:
        reasons.append(f"{n_old} row(s) may still be out of date")
    if compute.get("rows_emptied"):
        reasons.append(
            f"{compute['rows_emptied']} record(s) could not be checked, so may be out of date"
        )
    if compute.get("left_out"):
        reasons.append(
            f"{', '.join(compute['left_out'])} ran for the first record only, so the others "
            "may be out of date"
        )
    if blocked:
        return "failed", reasons, checks
    state = run.get("state")
    if entry.get("stopped") or (state == "stopped" and not entry.get("saved")):
        return "stopped", ["the run was stopped", *reasons], checks
    if not entry.get("saved"):
        if state == "running":
            return "failed", ["the run ended unexpectedly", *reasons], checks
        if state == "failed":
            error = run.get("error")
            return "failed", reasons or [str(error) if error else "the run failed"], checks
    if state == "failed" and n_failed and last:
        return "failed", reasons, checks
    return None, reasons, checks


def _progress(branch: str, folder: Path) -> list[dict[str, Any]]:
    """The run that holds the lock in *folder*, or one that died there."""
    lock = read_active_run_lock(folder, cleanup_stale=False)
    status = read_run_status(folder) or {}
    if lock is None and status.get("state") != "running":
        return []
    # The status file has the row counts, but may be left from an earlier run.
    same = lock is None or status.get("run_id") == lock.get("run_id")
    run = {**(lock or {}), **(status if same else {})}
    return [{
        "branch": branch,
        "run_id": run.get("run_id"),
        "state": "ended_unexpectedly" if lock is None else "running",
        "entry_point": run.get("entry_point"),
        "started_at": run.get("started_at"),
        "stages": list(run.get("stages") or []),
        "finished_stages": list(run.get("finished_stages") or []),
        "current_stage": run.get("current_stage"),
        "progress": run.get("progress"),
        "stop_requested": run.get("stop_requested"),
    }]


def _add_progress(cells: dict[str, dict[str, Any]], run: Mapping[str, Any]) -> None:
    current = run["current_stage"]
    if run["state"] == "ended_unexpectedly":
        if current in cells:
            cells[current]["state"] = "failed"
            cells[current]["reasons"] = ["the run ended unexpectedly"]
        return
    for sid in run["stages"]:
        if sid not in cells or sid in run["finished_stages"]:
            continue
        cells[sid]["state"] = "running" if sid == current else "queued"
        cells[sid]["reasons"] = []
        cells[sid]["progress"] = run["progress"] if sid == current else None


def _note_later_branches(
    cells: dict[str, dict[str, Any]], marked: set[str], last_saved: Mapping[str, str]
) -> None:
    """Say on a stage that gathers branches which of them were run after it."""
    for sid in marked:
        cell = cells[sid]
        if cell["state"] != "saved":
            continue
        later = [name for name, when in last_saved.items() if when > (cell["saved_at"] or "")]
        if later:
            verb = "has" if len(later) == 1 else "have"
            cell["reasons"].append(f"{', '.join(later)} {verb} been run since this was made")


def _fill_source_states(branches: Sequence[dict[str, Any]]) -> None:
    by_name = {b["name"]: b["cells"] for b in branches[1:]}
    by_name[PRIMARY_NAME] = branches[0]["cells"]
    for branch in branches:
        for sid, cell in branch["cells"].items():
            if cell["source"] in by_name:
                cell["source_state"] = by_name[cell["source"]][sid]["state"]
