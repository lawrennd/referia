"""Run a chained referia pipeline end to end (CIP-002D).

Stages are discovered under a study root with
:func:`referia.assess.compute.pipeline.discover_pipeline_edges`, which
orders them by store and ``inherit`` edges. Each stage in the run range is
opened fresh from disk, its ``execute`` buttons run over every row, and it
is saved before the next stage opens. Stages before the run range are not
opened; their declared outputs must already exist on disk.

Both ``referia run`` and ``RunButton`` call :func:`plan_run` and
:func:`execute_run`, so they share the study-root lock and run marker in
:mod:`referia.assess.runner`.
"""

from __future__ import annotations

import gc
import logging
import os
from dataclasses import dataclass, field as dc_field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from referia.assess.compute.pipeline import (
    WRITE_STORE_ROLES,
    _iter_role_stores,
    _load_referia_stage_metas,
    discover_pipeline_edges,
)
from referia.assess.runner import (
    PopulatePlanSummary,
    acquire_run_lock,
    plan_populate_button,
    read_stop_request,
    records_saved_by_flush,
    compute_functions_with_unknown_effect,
    kept_rows_warning,
    name_rows,
    rows_still_marked,
    run_populate_all_rows,
    unregistered_compute_functions,
    update_every_record,
)
from referia.assess.row_records import stage_records_path, write_stage_records
from referia.assess.run_record import RunRecord, source_for_entry_point
from referia.assess.snapshots import snapshot_before_run
from referia.assess.variants import (
    REUSED_STAGES_KEY,
    SharedStoreError,
    assert_writable_store,
    is_primary_only,
    read_variant_manifest,
    record_stage_inputs,
    stage_input_hashes,
    variant_freshness,
)
from referia.assess.stage_checks import (
    CheckSpecError,
    StageCheck,
    evaluate_check,
    expected_count,
    latest_accepted_value,
    parse_checks,
)
from referia.config.candidates import resolve_candidate_paths
from referia.util import dates

log = logging.getLogger(__name__)

__all__ = [
    "PipelineRunError",
    "RunPlan",
    "RunResult",
    "StagePlan",
    "StageResult",
    "execute_run",
    "missing_stage_outputs",
    "open_stage_reviewer",
    "plan_run",
    "select_run_stages",
]


class PipelineRunError(ValueError):
    """Raised when a run cannot be planned (unknown stage, bad range, ...)."""


@dataclass
class StagePlan:
    """What a run would do for one stage."""

    id: str
    path: str
    run: bool
    execute: list[str] = dc_field(default_factory=list)
    buttons: list[PopulatePlanSummary] = dc_field(default_factory=list)
    missing_outputs: list[str] = dc_field(default_factory=list)
    checks: list[StageCheck] = dc_field(default_factory=list)
    error: str | None = None
    # Set when rows could not be counted (``error``) but an execute button
    # may call an external service, judged from its raw spec.
    uncounted_external: bool = False
    # Execute field -> functions the selected compute profile lacks. Filled when
    # the plan is counted, from the raw config for a stage that did not open.
    unregistered: dict[str, list[str]] = dc_field(default_factory=dict)
    # Execute field -> functions that declare no effect, filled the same way.
    unknown_effects: dict[str, list[str]] = dc_field(default_factory=dict)
    # Records whose top-level compute failed or was left out, in words.
    compute_warnings: list[str] = dc_field(default_factory=list)

    @property
    def n_external_rows(self) -> int:
        return sum(b.n_to_run for b in self.buttons if b.has_external_effect)

    @property
    def n_unknown_rows(self) -> int:
        """Rows that may call an external service, apart from ``n_external_rows``."""
        return sum(
            b.n_to_run for b in self.buttons if b.unknown_effects and not b.has_external_effect
        )


@dataclass
class RunPlan:
    """Ordered stages for a run, with dry-run counts when they were computed."""

    root: Path
    stages: list[StagePlan]
    refresh: bool = False
    counted: bool = False
    # The ``variant.yml`` manifest when *root* is a ``_variants/<name>/`` folder (CIP-002F).
    variant: dict[str, Any] | None = None
    # The date that every stage is planned and run with (CIP-0046).
    run_date: date = dc_field(default_factory=lambda: dates.utc_today())

    @property
    def run_stages(self) -> list[StagePlan]:
        return [s for s in self.stages if s.run]

    @property
    def missing_ancestors(self) -> dict[str, list[str]]:
        """Stages outside the run range whose declared outputs are absent."""
        return {
            s.id: list(s.missing_outputs)
            for s in self.stages
            if not s.run and s.missing_outputs
        }

    @property
    def n_external_rows(self) -> int:
        return sum(s.n_external_rows for s in self.run_stages)

    @property
    def n_unknown_rows(self) -> int:
        return sum(s.n_unknown_rows for s in self.run_stages)

    @property
    def unknown_effect_functions(self) -> dict[str, dict[str, list[str]]]:
        """Functions in the run stages that do not say what they affect, by button."""
        return {s.id: s.unknown_effects for s in self.run_stages if s.unknown_effects}

    @property
    def uncounted_external_stages(self) -> list[str]:
        """Run stages whose external calls could not be counted before running."""
        return [s.id for s in self.run_stages if s.uncounted_external]

    @property
    def unregistered_functions(self) -> dict[str, dict[str, list[str]]]:
        """Run stages with buttons whose every row would fail on a missing function."""
        return {s.id: s.unregistered for s in self.run_stages if s.unregistered}

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.n_external_rows or self.uncounted_external_stages)

    @property
    def check_names(self) -> set[str]:
        return {c.name for s in self.run_stages for c in s.checks}


@dataclass
class StageResult:
    id: str
    n_ok: int = 0
    n_fail: int = 0
    executed: list[str] = dc_field(default_factory=list)
    failures: dict[str, list[str]] = dc_field(default_factory=dict)
    failure_causes: dict[str, list[dict[str, Any]]] = dc_field(default_factory=dict)
    checks: list[dict[str, Any]] = dc_field(default_factory=list)
    saved: bool = False
    error: str | None = None
    # Rows whose result was emptied because their input is now empty.
    n_cleared: int = 0
    # Rows that may hold an out-of-date result after the run, in words.
    warnings: list[str] = dc_field(default_factory=list)
    # For a variant stage: whether its results now count as current.
    current: bool | None = None


@dataclass
class RunResult:
    run_id: str
    stages: list[StageResult] = dc_field(default_factory=list)
    state: str = "completed"
    error: str | None = None
    accepted: bool | None = None
    snapshot: str | None = None

    @property
    def ok(self) -> bool:
        return self.state == "completed"

    @property
    def n_fail(self) -> int:
        return sum(s.n_fail for s in self.stages)


def missing_stage_outputs(stage_path: str | Path, meta: Mapping[str, Any]) -> list[str]:
    """Declared ``output``/``pack`` stores of a stage that do not exist on disk."""
    base = Path(stage_path).parent
    missing: list[str] = []
    for _role, key in _iter_role_stores(meta, WRITE_STORE_ROLES):
        if not (base / os.path.expandvars(key)).exists():
            missing.append(key)
    return sorted(set(missing))


def _ancestors(target: str, edges: Sequence[Mapping[str, str]]) -> set[str]:
    parents: dict[str, set[str]] = {}
    for e in edges:
        parents.setdefault(e["to"], set()).add(e["from"])
    seen: set[str] = set()
    todo = [target]
    while todo:
        node = todo.pop()
        for p in parents.get(node, ()):
            if p not in seen:
                seen.add(p)
                todo.append(p)
    return seen


def _descendants(source: str, edges: Sequence[Mapping[str, str]]) -> set[str]:
    children: dict[str, set[str]] = {}
    for e in edges:
        children.setdefault(e["from"], set()).add(e["to"])
    seen: set[str] = set()
    todo = [source]
    while todo:
        node = todo.pop()
        for c in children.get(node, ()):
            if c not in seen:
                seen.add(c)
                todo.append(c)
    return seen


def select_run_stages(
    ordered: Sequence[str],
    edges: Sequence[Mapping[str, str]],
    executes: Mapping[str, Sequence[str]],
    *,
    to: str | None = None,
    from_stage: str | None = None,
    only: str | None = None,
) -> tuple[list[str], set[str]]:
    """Return ``(stages_in_scope, stages_to_run)`` in pipeline order.

    The scope is ``to`` and its ancestors (every stage when ``to`` is
    omitted). ``from_stage`` runs that stage and its descendants within the
    scope; without it the run starts at the first scoped stage that declares
    ``execute``. ``only`` is ``from_stage == to == only``.
    """
    if only is not None:
        if to is not None or from_stage is not None:
            raise PipelineRunError("--only cannot be combined with --from or --to")
        to = from_stage = only
    known = set(ordered)
    for name, value in (("--to", to), ("--from", from_stage)):
        if value is not None and value not in known:
            raise PipelineRunError(
                f"{name} {value!r} is not a stage; known stages: {', '.join(ordered)}"
            )

    if to is not None:
        keep = _ancestors(to, edges) | {to}
        scope = [s for s in ordered if s in keep]
    else:
        scope = list(ordered)

    if from_stage is not None:
        if from_stage not in scope:
            raise PipelineRunError(
                f"--from {from_stage!r} is not an ancestor of --to {to!r}"
            )
        downstream = _descendants(from_stage, edges) | {from_stage}
        run = {s for s in scope if s in downstream}
    else:
        first = next((i for i, s in enumerate(scope) if executes.get(s)), None)
        run = set(scope[first:]) if first is not None else set()
    return scope, run


def open_stage_reviewer(
    stage_path: str | Path,
    root: str | Path,
    *,
    compute_profile: str | None = None,
    candidate_paths: Sequence[str] | None = None,
    run_date: date | None = None,
):
    """Open one stage from disk the way the root server does.

    In a variant folder the stage configs and shared stores are links into
    the primary study, so the primary root is also allowed for reading and
    holds the candidate code. Stores still resolve against the variant
    folder, where the stage is opened. Under the development profile the
    candidate code defaults to ``_compute`` there.
    """
    from referia.assess.web_review import WebReviewer

    path = Path(stage_path)
    root_str = str(Path(root).expanduser().resolve())
    allowed = [root_str]
    project_root = root_str
    variant = read_variant_manifest(root_str)
    if variant is not None:
        project_root = str(Path(variant["primary_root"]).expanduser().resolve())
        allowed.append(project_root)
    return WebReviewer(
        path.name,
        str(path.parent),
        allowed_roots=allowed,
        compute_profile=compute_profile,
        candidate_paths=resolve_candidate_paths(
            compute_profile, candidate_paths, project_root
        ),
        project_root=project_root,
        run_date=run_date,
    )


Opener = Callable[[str], Any]


def _default_opener(root: Path, compute_profile, candidate_paths, run_date: date) -> Opener:
    def _open(stage_path: str):
        return open_stage_reviewer(
            stage_path,
            root,
            compute_profile=compute_profile,
            candidate_paths=candidate_paths,
            run_date=run_date,
        )

    return _open


def _execute_list(meta: Mapping[str, Any]) -> list[str]:
    raw = meta.get("execute")
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if isinstance(x, str) and x.strip()]


def _iter_dicts(node: Any):
    if isinstance(node, Mapping):
        yield node
        for value in node.values():
            yield from _iter_dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_dicts(item)


def _raw_execute_buttons(
    meta: Mapping[str, Any], execute: Sequence[str]
) -> dict[str, Mapping[str, Any]]:
    """The *execute* buttons that appear in the raw config, by field."""
    found: dict[str, Mapping[str, Any]] = {}
    for node in _iter_dicts(meta):
        if node.get("type") == "PopulateButton" and node.get("field") in execute:
            found.setdefault(str(node["field"]), node)
    return found


def _raw_execute_functions(
    meta: Mapping[str, Any],
    execute: Sequence[str],
    reviewer: Any | None,
    find: Callable[[Any, Any], list[str]],
) -> dict[str, list[str]]:
    """What *find* returns for the compute of each raw *execute* button, by field.

    *reviewer* is any stage already opened under the same compute profile. It
    supplies the function registry, which is unknown without one.
    """
    from referia.assess.runner import build_populate_compute_spec

    out: dict[str, list[str]] = {}
    for name, spec in _raw_execute_buttons(meta, execute).items():
        found = find(reviewer, build_populate_compute_spec(dict(spec), name))
        if found:
            out[name] = found
    return out


def _raw_execute_may_be_external(
    meta: Mapping[str, Any], execute: Sequence[str], reviewer: Any | None
) -> bool:
    """Judge from the raw config whether any *execute* button may be external.

    Buttons that only exist after template expansion cannot be found in the
    raw config and count as possibly external. *reviewer* (any stage already
    opened under the same compute profile) supplies the effect registry. A
    function whose effect is not known counts as possibly external, unless it
    is a built-in known to work only on local files and values.
    """
    from referia.assess.runner import (
        LOCAL_BUILTIN_FUNCTIONS,
        build_populate_compute_spec,
        compute_functions_with_unknown_effect,
        compute_spec_has_external_effect,
    )

    found = _raw_execute_buttons(meta, execute)
    for name in execute:
        spec = found.get(name)
        if spec is None:
            return True
        compute = build_populate_compute_spec(dict(spec), name)
        if compute_spec_has_external_effect(reviewer, compute):
            return True
        unknown = compute_functions_with_unknown_effect(reviewer, compute)
        if set(unknown) - LOCAL_BUILTIN_FUNCTIONS:
            return True
    return False


def plan_run(
    root: str | Path,
    *,
    to: str | None = None,
    from_stage: str | None = None,
    only: str | None = None,
    refresh: bool = False,
    count_rows: bool = True,
    compute_profile: str | None = None,
    candidate_paths: Sequence[str] | None = None,
    opener: Opener | None = None,
    run_date: date | None = None,
) -> RunPlan:
    """Order the study's stages and, with *count_rows*, dry-run each button.

    *run_date* is the date that flows are given, by default today's in UTC.
    :func:`execute_run` takes it from the plan, so both use the same one.

    Counting opens every stage in the run range from its current state on
    disk. A stage whose inputs an earlier stage in the run has yet to write
    may fail to open; its ``error`` records why and its counts stay empty.
    """
    run_date = run_date or dates.utc_today()
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise PipelineRunError(f"study root {root_path} is not a directory")
    metas = {m["id"]: m for m in _load_referia_stage_metas(root_path)}
    if not metas:
        raise PipelineRunError(f"no layout: referia stages found under {root_path}")
    found = discover_pipeline_edges(
        root_path,
        stages=list(metas.values()),
    )
    executes = {sid: _execute_list(m["meta"]) for sid, m in metas.items()}
    variant = read_variant_manifest(root_path)
    primary_only: set[str] = set()
    if variant is not None:
        try:
            primary_only = {
                sid for sid, m in metas.items() if is_primary_only(m["meta"])
            }
        except ValueError as exc:
            raise PipelineRunError(str(exc)) from exc
        named = sorted(primary_only & {to, from_stage, only})
        if named:
            raise PipelineRunError(
                f"stage {named[0]!r} is primary-only; run it in the primary study"
            )
    scope, run = select_run_stages(
        found["stages"],
        found["edges"],
        executes,
        to=to,
        from_stage=from_stage,
        only=only,
    )
    if (
        variant is not None
        and from_stage is None
        and only is None
        and (to is None or to in variant["owned_stages"])
    ):
        # The variant's own stages, or only those from each out-of-date one on. They
        # may lie on separate paths, so one starting stage would not reach them all.
        own = [s for s in scope if s in variant["owned_stages"]]
        stale = set(variant_freshness(root_path)["stale_stages"])
        starts = [s for s in own if s in stale] or own
        run = {s for s in scope if any(
            s == start or s in _descendants(start, found["edges"]) for start in starts
        )}
    if variant is not None:
        # A primary-only stage is linked, not owned: a range run skips it
        # (it was refused above if the caller named it).
        run -= primary_only
        _refuse_unowned(variant, [s for s in scope if s in run])
    open_stage = opener or _default_opener(root_path, compute_profile, candidate_paths, run_date)

    stages: list[StagePlan] = []
    registry_reviewer: Any | None = None
    reviewer: Any | None = None
    for sid in scope:
        if reviewer is not None and reviewer is not registry_reviewer:
            # A stage table can run to gigabytes; release it before the next opens.
            reviewer = None
            gc.collect()
        meta = metas[sid]["meta"]
        path = metas[sid]["path"]
        plan = StagePlan(
            id=sid,
            path=path,
            run=sid in run,
            execute=executes[sid],
            missing_outputs=missing_stage_outputs(path, meta),
        )
        if plan.run:
            try:
                plan.checks = parse_checks(meta.get("checks"))
            except CheckSpecError as exc:
                raise PipelineRunError(f"{sid}: {exc}") from exc
            for check in plan.checks:
                # A mistake in the choices file is found now, not after the stage has run.
                try:
                    expected_count(check, Path(path).parent)
                except ValueError as exc:
                    raise PipelineRunError(f"{sid}: check {check.name!r}: {exc}") from exc
        if plan.run and count_rows and plan.execute:
            try:
                reviewer = open_stage(path)
                registry_reviewer = registry_reviewer or reviewer
                updates = update_every_record(reviewer)
                if updates.failures:
                    cause = failure_causes(updates.failures)[0]["error"]
                    plan.compute_warnings.append(
                        f"compute: failed for {len(updates.failures)} record(s): "
                        f"{name_rows(list(updates.failures))} ({cause})"
                    )
                plan.compute_warnings += updates.warnings()
                for spec in reviewer.resolve_execute_specs():
                    plan.buttons.append(
                        plan_populate_button(
                            reviewer,
                            str(spec["field"]),
                            spec,
                            force_refresh=refresh,
                        )
                    )
                plan.unregistered = {
                    b.field: list(b.unregistered) for b in plan.buttons if b.unregistered
                }
                plan.unknown_effects = {
                    b.field: list(b.unknown_effects) for b in plan.buttons if b.unknown_effects
                }
            except Exception as exc:
                plan.error = _error_text(exc)
                plan.buttons = []
                plan.uncounted_external = _raw_execute_may_be_external(
                    meta, plan.execute, registry_reviewer
                )
                plan.unregistered = _raw_execute_functions(
                    meta, plan.execute, registry_reviewer, unregistered_compute_functions
                )
                plan.unknown_effects = _raw_execute_functions(
                    meta, plan.execute, registry_reviewer, compute_functions_with_unknown_effect
                )
        stages.append(plan)
    # Planning opens whole stage tables; free them before execution opens them again.
    reviewer = registry_reviewer = None
    gc.collect()
    return RunPlan(
        root=root_path, stages=stages, refresh=refresh, counted=count_rows, variant=variant,
        run_date=run_date,
    )


def _refuse_unowned(variant: Mapping[str, Any], run_ids: Sequence[str]) -> None:
    """Refuse a variant run that would rerun a stage whose stores it shares."""
    owned = set(variant["owned_stages"])
    shared = [sid for sid in run_ids if sid not in owned]
    if shared:
        start = f"its own stages are {', '.join(variant['owned_stages'])}"
        reused = variant.get(REUSED_STAGES_KEY) or {}
        if shared[0] in reused:
            raise PipelineRunError(
                f"variant {variant['name']!r} reuses the results of {shared[0]} from "
                f"variant {reused[shared[0]]!r}; {start}, or run {shared[0]} there"
            )
        raise PipelineRunError(
            f"variant {variant['name']!r} shares the stores of "
            f"{', '.join(shared)} with the primary run; {start}"
        )


def _stage_write_targets(root: Path, stage_id: str, stage_path: str | Path, meta: Mapping[str, Any]) -> list[Path]:
    """Paths a run of this stage writes: its ``output``/``pack`` stores and row records."""
    base = Path(stage_path).parent
    targets = [base / os.path.expandvars(key) for _, key in _iter_role_stores(meta, WRITE_STORE_ROLES)]
    targets.append(stage_records_path(root, stage_id))
    return targets


def _check_variant_writes(root: Path, stage_id: str, stage_path: str | Path, meta: Mapping[str, Any]) -> None:
    """Refuse a variant stage whose write targets are links or resolve outside *root*."""
    for target in _stage_write_targets(root, stage_id, stage_path, meta):
        try:
            assert_writable_store(target, root)
        except SharedStoreError as exc:
            raise PipelineRunError(f"{stage_id}: {exc}") from None


def _linked_files(root: Path) -> dict[str, tuple[int, int]]:
    """``{path: (size, mtime_ns)}`` for each primary file a variant folder links to."""
    seen: dict[str, tuple[int, int]] = {}

    def _note(path: Path) -> None:
        st = path.stat()
        seen[str(path)] = (st.st_size, st.st_mtime_ns)

    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            link = Path(dirpath) / name
            if not link.is_symlink() or not link.exists():
                continue
            target = link.resolve()
            if target.is_dir():
                for sub in target.rglob("*"):
                    if sub.is_file():
                        _note(sub)
            else:
                _note(target)
    return seen


def _check_linked_unchanged(before: Mapping[str, tuple[int, int]], stage_id: str) -> None:
    changed = []
    for path, stamp in before.items():
        p = Path(path)
        if not p.exists() or (p.stat().st_size, p.stat().st_mtime_ns) != stamp:
            changed.append(path)
    if changed:
        raise PipelineRunError(
            f"{stage_id}: the variant run changed shared primary file(s) "
            + ", ".join(sorted(changed))
        )


def failure_causes(
    failures: Mapping[Any, BaseException],
    *,
    limit: int = 3,
    width: int = 200,
    clean: Callable[[str], str] = str,
) -> list[dict[str, Any]]:
    """Group row failures by exception type and message, most common first.

    Messages are truncated to *width* characters because provider errors can
    echo request text. *clean* is applied first, so that a path it removes is
    not cut in two.
    """
    counts: dict[str, int] = {}
    first: dict[str, str] = {}
    for idx, exc in failures.items():
        text = clean(f"{type(exc).__name__}: {exc}".splitlines()[0])[:width]
        counts[text] = counts.get(text, 0) + 1
        first.setdefault(text, str(idx))
    ranked = sorted(counts, key=lambda t: -counts[t])[:limit]
    return [{"error": t, "count": counts[t], "first": first[t]} for t in ranked]


def _run_stage_checks(
    stage: StagePlan,
    sres: StageResult,
    record: RunRecord,
    accept: Mapping[str, str],
) -> str | None:
    """Evaluate *stage*'s checks into *sres* and the run record.

    Returns the name of the first failed ``stop`` check without a reason.
    """
    stage_dir = Path(stage.path).parent
    stop: str | None = None
    for check in stage.checks:
        previous = None
        if check.max_change is not None:
            previous = latest_accepted_value(
                record.study_root,
                stage.id,
                check.name,
                variant=record.data.get("variant"),
                exclude_run=record.run_id,
            )
        entry = evaluate_check(
            check, stage_dir, previous=previous, accept_reason=accept.get(check.name)
        )
        sres.checks.append(entry)
        if stop is None and check.on_fail == "stop" and not entry["passed"] and not entry.get("accepted"):
            stop = check.name
    record.stage_checks(stage.id, sres.checks)
    return stop


STOPPED_AFTER_BATCH = "stopped after batch"


def _error_text(exc: BaseException) -> str:
    """*exc* with its notes, which name the record that a top-level compute failed for."""
    notes = [str(note) for note in getattr(exc, "__notes__", ())]
    return f"{type(exc).__name__}: {exc}" + (f" ({'; '.join(notes)})" if notes else "")


def _stop_requested(root: Path, run_id: str) -> bool:
    return read_stop_request(root, run_id) is not None


def _stop_block(stop: Mapping[str, Any]) -> dict[str, Any]:
    return {k: stop.get(k) for k in ("mode", "requested_at", "source")}


def _row_failure_error(sres: StageResult) -> str:
    """Headline for a stage that finished with failed rows (CIP-0034)."""
    msg = f"{sres.n_fail} row(s) failed in {sres.id}"
    for groups in sres.failure_causes.values():
        if groups:
            msg += f": {groups[0]['error']}"
            break
    return msg


def _mark_stopped(result: RunResult, record: RunRecord, root: Path, run_id: str) -> None:
    result.state = "stopped"
    result.error = STOPPED_AFTER_BATCH
    stop = read_stop_request(root, run_id)
    if stop is not None:
        record.data["stop"] = _stop_block(stop)


def _write_saved_records(
    root: Path,
    stage_id: str,
    reviewer: Any,
    target: str | None,
    pending: list[Any],
    run_id: str,
) -> None:
    """Write the *pending* records a batch flush has made true, and drop them from it.

    Called after each batch, so that a run that dies mid-stage leaves a record
    for the rows it saved. Records that could not be written stay pending for
    the next batch or the stage's own save.
    """
    ready = records_saved_by_flush(reviewer, target, pending)
    if ready and write_stage_records(root, stage_id, ready, run_id) is not None:
        written = {id(r) for r in ready}
        pending[:] = [r for r in pending if id(r) not in written]


def _note_rows_still_marked(
    reviewer: Any,
    stage_id: str,
    finished: Sequence[tuple[dict, Any, dict[str, Any]]],
    sres: StageResult,
    record: RunRecord,
) -> None:
    """Warn about rows that the run left marked out of date.

    Failed rows and kept rows are reported already, so they are left out.
    """
    reported: set[Any] = set()
    for _spec, out, _counts in finished:
        reported.update(out.failures, out.kept)
    for spec, out, counts in finished:
        rows = rows_still_marked(reviewer, spec, apart_from=reported)
        if not rows:
            continue
        reported.update(rows)
        record.button_counts(stage_id, out.field, **counts, still_marked=len(rows))
        sres.warnings.append(
            f"{out.field}: {len(rows)} row(s) are still marked out of date: {name_rows(rows)}"
        )


def execute_run(
    plan: RunPlan,
    *,
    allow_partial: bool = False,
    entry_point: str = "cli",
    run_id: str | None = None,
    compute_profile: str | None = None,
    candidate_paths: Sequence[str] | None = None,
    opener: Opener | None = None,
    on_event: Callable[[str, Mapping[str, Any]], None] | None = None,
    accept: Mapping[str, str] | None = None,
    snapshot: bool = True,
    launched_by: str | None = None,
) -> RunResult:
    """Run every stage marked ``run`` in *plan*, holding the study-root lock.

    With *snapshot*, run stages that already have output are copied to
    ``_snapshots/`` first (CIP-0030); if that fails the run stops before any
    stage opens.

    *launched_by* names who started the run, and defaults to the local
    identity of this process (CIP-0038).

    Raises :class:`PipelineRunError` before taking the lock when a stage
    outside the run range lacks its saved output, or when *accept* names a
    check no run stage declares. Raises
    :class:`referia.assess.runner.RunAlreadyActiveError` when another run
    holds the lock. A stage with failed rows is saved, then the run stops
    unless *allow_partial*. A failed ``on_fail: stop`` check with no reason
    in *accept* also stops the run after its stage has saved.
    """
    missing = plan.missing_ancestors
    if missing:
        detail = "; ".join(f"{sid}: {', '.join(paths)}" for sid, paths in missing.items())
        raise PipelineRunError(f"stages outside the run have no saved output ({detail})")
    accept = dict(accept or {})
    unknown = sorted(set(accept) - plan.check_names)
    if unknown:
        raise PipelineRunError(
            f"--accept names no check in this run: {', '.join(unknown)}"
        )

    open_stage = opener or _default_opener(
        plan.root, compute_profile, candidate_paths, plan.run_date
    )
    emit = on_event or (lambda _event, _info: None)
    run_stages = plan.run_stages
    variant = plan.variant
    stage_metas: dict[str, Mapping[str, Any]] = {}
    linked_before: dict[str, tuple[int, int]] = {}
    if variant is not None:
        _refuse_unowned(variant, [s.id for s in run_stages])
        stage_metas = {
            m["id"]: m.get("meta") or {} for m in _load_referia_stage_metas(plan.root)
        }
        for stage in run_stages:
            _check_variant_writes(plan.root, stage.id, stage.path, stage_metas.get(stage.id, {}))
        linked_before = _linked_files(plan.root)
    lock = acquire_run_lock(
        plan.root,
        stages=[s.id for s in run_stages],
        stage_paths={s.id: s.path for s in run_stages},
        entry_point=entry_point,
        run_id=run_id,
    )
    result = RunResult(run_id=lock.run_id)
    record = RunRecord.start(
        plan.root,
        source_for_entry_point(entry_point),
        lock.run_id,
        options={"refresh": bool(plan.refresh), "allow_partial": bool(allow_partial)},
        launched_by=launched_by,
        run_date=plan.run_date,
    )
    if variant is not None:
        record.set_variant(variant["name"], variant["primary_root"])
        record.write()
    try:
        if snapshot:
            taken = snapshot_before_run(plan, lock.run_id)
            result.snapshot = taken.name if taken else None
            record.data["snapshot"] = result.snapshot
            emit("snapshot_taken", {"snapshot": result.snapshot})
        for stage in run_stages:
            if _stop_requested(plan.root, lock.run_id):
                _mark_stopped(result, record, plan.root, lock.run_id)
                break
            sres = StageResult(id=stage.id)
            result.stages.append(sres)
            lock.mark_stage_started(stage.id)
            record.stage_started(stage.id, stage.path, write=False)
            emit("stage_started", {"stage": stage.id})
            reviewer = None  # release the previous stage's table before opening this one
            gc.collect()
            inputs_read = (
                stage_input_hashes(plan.root, stage.id) if variant is not None else None
            )
            reviewer = open_stage(stage.path)
            record.stage_parameters(stage.id, reviewer, write=False)
            record.stage_run_date(stage.id, reviewer, write=False)
            record.stage_code(stage.id, reviewer)
            updates = update_every_record(reviewer)
            if updates.failures:
                causes = failure_causes(updates.failures, clean=record.shareable_text)
                sres.n_fail += len(updates.failures)
                sres.failures["compute"] = [str(i) for i in updates.failures]
                sres.failure_causes["compute"] = causes
                record.stage_compute(stage.id, failed=len(updates.failures), errors=causes)
            if updates.emptied or updates.left_out:
                sres.warnings += updates.warnings()
                record.stage_compute(
                    stage.id, emptied=len(updates.emptied), left_out=updates.left_out
                )
            pending_records: list = []  # rows whose record is not written yet
            stopped = False
            finished: list[tuple[dict, Any, dict[str, Any]]] = []
            for spec in reviewer.resolve_execute_specs():
                if _stop_requested(plan.root, lock.run_id):
                    stopped = True
                    break
                field = str(spec["field"])
                lock.mark_stage_started(stage.id, button_field=field)
                emit("button_started", {"stage": stage.id, "field": field})
                planned = next((b for b in stage.buttons if b.field == field), None)
                done = {"ok": 0, "fail": 0}

                def _progress(step, _stage=stage.id, _field=field, _planned=planned):
                    # ``reviewer`` is not bound as a default: that would keep
                    # this stage's table alive while the next one opens.
                    pending_records.extend(step.records)
                    if step.saved_ok:
                        _write_saved_records(
                            plan.root, _stage, reviewer, step.target, pending_records, lock.run_id
                        )
                    done["ok"] += step.n_ok
                    done["fail"] += step.n_fail
                    lock.mark_progress(
                        _stage,
                        button_field=_field,
                        rows_ok=done["ok"],
                        rows_failed=done["fail"],
                        rows_total=_planned.n_to_run if _planned is not None else None,
                    )
                    record.button_counts(
                        _stage, _field, ok=done["ok"], failed=done["fail"]
                    )
                    emit(
                        "batch_finished",
                        {
                            "stage": _stage,
                            "field": _field,
                            "n_ok": done["ok"],
                            "n_fail": done["fail"],
                            "n_total": _planned.n_to_run if _planned is not None else None,
                            "errors": failure_causes(step.failures),
                        },
                    )

                out = run_populate_all_rows(
                    reviewer, field, spec, force_refresh=plan.refresh, on_batch=_progress,
                    should_stop=lambda: _stop_requested(plan.root, lock.run_id),
                )
                if out.missing_compute_spec:
                    raise PipelineRunError(
                        f"{stage.id}: button {field!r} has no compute"
                    )
                causes = (
                    failure_causes(out.failures, clean=record.shareable_text)
                    if out.failures
                    else []
                )
                counts: dict[str, Any] = {
                    "total": out.n_total,
                    "ok": out.n_ok,
                    "failed": out.n_fail,
                    "skipped": max(0, out.n_skipped - len(out.cleared)),
                    "cleared": len(out.cleared),
                    "kept": len(out.kept),
                    "errors": causes or None,
                }
                record.button_counts(stage.id, field, **counts)
                finished.append((spec, out, counts))
                sres.n_cleared += len(out.cleared)
                if out.kept:
                    sres.warnings.append(kept_rows_warning(field, out.kept))
                sres.executed.append(field)
                sres.n_ok += out.n_ok
                sres.n_fail += out.n_fail
                if out.failures:
                    sres.failures[field] = [str(i) for i in out.failures]
                    sres.failure_causes[field] = causes
                emit(
                    "button_finished",
                    {"stage": stage.id, "field": field, "n_ok": out.n_ok, "n_fail": out.n_fail,
                     "n_cleared": len(out.cleared)},
                )
                if out.stopped:
                    stopped = True
                    break
            if not stopped and _stop_requested(plan.root, lock.run_id):
                stopped = True
            if not stopped:
                # After every button, because two buttons can share one box.
                _note_rows_still_marked(reviewer, stage.id, finished, sres, record)
            if variant is not None:
                _check_variant_writes(plan.root, stage.id, stage.path, stage_metas.get(stage.id, {}))
            reviewer.save_flows()
            code_run = record.stage_code(stage.id, reviewer, write=False)
            sres.saved = True
            write_stage_records(plan.root, stage.id, pending_records, lock.run_id)
            if stopped:
                # The stage keeps its rows but is not finished: no checks, not current.
                record.stage_saved(stage.id, write=False)
                record._stage(stage.id)["stopped"] = True
                _mark_stopped(result, record, plan.root, lock.run_id)
                emit("stage_stopped", {"stage": stage.id, "n_ok": sres.n_ok, "n_fail": sres.n_fail})
                break
            if variant is not None:
                _check_linked_unchanged(linked_before, stage.id)
            lock.mark_stage_saved(stage.id, rows_ok=sres.n_ok, rows_failed=sres.n_fail)
            record.stage_saved(stage.id)
            emit(
                "stage_saved",
                {"stage": stage.id, "n_ok": sres.n_ok, "n_fail": sres.n_fail,
                 "executed": list(sres.executed), "warnings": list(sres.warnings)},
            )
            if stage.checks:
                reviewer = None  # checks re-read the saved stores
                gc.collect()
                stop = _run_stage_checks(stage, sres, record, accept)
                emit("checks_finished", {"stage": stage.id, "checks": list(sres.checks)})
                if stop:
                    result.state = "failed"
                    check_error = f"check {stop!r} failed in {stage.id}"
                    # A total populate failure is the cause; the check is the
                    # consequence (CIP-0034). Checks still run and are recorded.
                    if sres.n_ok == 0 and sres.n_fail:
                        result.error = f"{_row_failure_error(sres)}; {check_error}"
                    else:
                        result.error = check_error
                    break
            if sres.n_fail and not allow_partial:
                result.state = "failed"
                result.error = _row_failure_error(sres)
                break
            if inputs_read is not None:
                sres.current = not sres.n_fail and not updates.emptied and record_stage_inputs(
                    plan.root,
                    stage.id,
                    lock.run_id,
                    inputs_read,
                    refreshed=bool(plan.refresh),
                    recomputed=sres.n_ok > 0 or sres.n_cleared > 0,
                    code=code_run,
                )
        else:
            if result.n_fail:
                result.state = "partial"
    except Exception as exc:
        result.state = "failed"
        result.error = _error_text(exc)
        if result.stages and not result.stages[-1].saved:
            result.stages[-1].error = result.error
        lock.release(state="failed", error=result.error)
        record.finish("failed", result.error)
        raise
    except BaseException as exc:
        result.state = "stopped"
        result.error = type(exc).__name__
        stop = read_stop_request(plan.root, lock.run_id)
        if stop is not None:
            record.data["stop"] = _stop_block(stop)
        lock.release(state="stopped", error=result.error)
        record.finish("stopped", result.error)
        raise
    lock.release(
        state="completed" if result.state == "completed" else result.state,
        error=result.error,
    )
    record.finish(result.state, result.error)
    result.accepted = bool(record.data.get("accepted"))
    emit("run_finished", {"state": result.state, "error": result.error, "accepted": result.accepted})
    return result
