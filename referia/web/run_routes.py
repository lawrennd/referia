"""CIP-002D ``RunButton`` routes: dry-run, confirm, start and poll a pipeline run.

The button's settings (``to``, ``from``, ``only``, ``refresh``,
``allow_partial``, ``root``) are read from the interface config on the
server, never from the request, so a browser cannot widen a run or force a
refresh that the config does not offer.

Every route is a ``POST`` so the root-mode ``{config_path:path}`` variants
cannot be shadowed by the catch-all ``GET /{config_path:path}`` page route.

``POST /run-pipeline/{name}/plan``
    Dry-run the stages and return a confirmation panel (row counts, external
    calls, missing ancestor outputs).

``POST /run-pipeline/{name}/start``
    Spawn ``referia run --yes --entry-point web`` in a separate process and
    return a status panel that polls.

``POST /run-pipeline/{name}/status``
    Report the run from ``.referia-run/status.json``; stop polling once the
    run reaches a terminal state.

``POST /run-pipeline/{name}/stop``
    Ask the run to stop after its current batch (``mode=after_batch``) or at
    once (``mode=now``, SIGTERM) (CIP-0031).
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from referia.assess.pipeline_run import PipelineRunError, RunPlan, plan_run
from referia.assess.run_record import RunRecord
from referia.assess.runner import (
    STOP_MODES,
    RunNotActiveError,
    kept_rows_warning,
    read_active_run_lock,
    read_run_status,
    request_run_stop,
    stop_run_now,
)
from referia.identity import local_identity
from referia.web.check_panel import is_failed, render_check_items
from referia.web.page_token import require_page_token
from referia.web.path_safety import is_path_under_any_root
from referia.web.render import _url_path_segment, run_button_name
from referia.web.responses import _esc, _log_route_error, _user_error_html
from referia.web.reviewers import _reviewer, _reviewer_config_file, _root_reviewer

router = APIRouter()
root_router = APIRouter()

# Starting a run can cost money, so these routes need the page's token (CIP-0045).
_FROM_OUR_PAGE = [Depends(require_page_token)]

_TERMINAL_STATES = frozenset({"completed", "failed", "partial", "stopped"})
_LOG_TAIL_LINES = 20
_STOP_SLOW_SECONDS = 30


def _run_button_spec(reviewer: Any, name: str) -> dict:
    for spec in reviewer.get_widget_specs():
        if spec.get("type") == "RunButton" and run_button_name(spec) == name:
            return spec
    raise HTTPException(status_code=404, detail="Unknown run button")


def _study_root(request: Request, reviewer: Any, spec: dict) -> Path:
    config_file = _reviewer_config_file(reviewer)
    if config_file is None:
        raise HTTPException(status_code=404, detail="Run button needs a config on disk")
    rel = str((spec.get("args") or {}).get("root") or ".")
    root = (config_file.parent / rel).resolve()
    state = request.app.state
    allowed = [getattr(state, "root", None) or getattr(state, "directory", None)]
    if not is_path_under_any_root(root, [a for a in allowed if a is not None]):
        raise HTTPException(status_code=403, detail="Run root outside the served directory")
    return root


def _run_settings(spec: dict) -> dict[str, Any]:
    args = spec.get("args") or {}

    def _opt(key: str) -> str | None:
        value = args.get(key)
        return str(value) if value not in (None, "") else None

    return {
        "to": _opt("to"),
        "from_stage": _opt("from"),
        "only": _opt("only"),
        "refresh": bool(args.get("refresh", False)),
        "allow_partial": bool(args.get("allow_partial", False)),
    }


def _plan(request: Request, root: Path, settings: dict, *, count_rows: bool) -> RunPlan:
    state = request.app.state
    return plan_run(
        root,
        to=settings["to"],
        from_stage=settings["from_stage"],
        only=settings["only"],
        refresh=settings["refresh"],
        count_rows=count_rows,
        compute_profile=getattr(state, "compute_profile", None),
        candidate_paths=getattr(state, "explicit_candidate_paths", None),
    )


def _route(name: str, action: str) -> str:
    return f"/run-pipeline/{_url_path_segment(name)}/{action}"


def _plan_html(plan: RunPlan, name: str) -> str:
    rows: list[str] = []
    for stage in plan.stages:
        if not stage.run:
            if stage.missing_outputs:
                note = "missing output: " + ", ".join(stage.missing_outputs)
                rows.append(f"<li class=\"run-stage-missing\">{_esc(stage.id)}: {_esc(note)}</li>")
            else:
                rows.append(f"<li class=\"run-stage-skip\">{_esc(stage.id)}: saved</li>")
            continue
        parts: list[str] = []
        for button in stage.buttons:
            ext = " [external]" if button.has_external_effect else ""
            if button.unknown_effects:
                ext += f" [effect unknown: {', '.join(button.unknown_effects)}]"
            parts.append(
                f"{button.field}: {button.n_to_run} of {button.n_total} row(s) to run"
                + (f", {len(button.to_clear)} to clear (input now empty)" if button.to_clear else "")
                + ext
            )
        if stage.error:
            parts.append("rows not counted (inputs not ready)")
            if stage.uncounted_external:
                parts.append("may call an external service [external]")
            parts += [
                f"{field}: effect unknown: {', '.join(names)}"
                for field, names in stage.unknown_effects.items()
            ]
        if not stage.execute:
            parts.append("save only")
        detail = "; ".join(parts)
        rows.append(f"<li class=\"run-stage\">{_esc(stage.id)}: {_esc(detail)}</li>")

    body = f'<ul class="run-plan">{"".join(rows)}</ul>'
    missing = plan.missing_ancestors
    if missing:
        names = ", ".join(sorted(missing))
        return (
            f'<div class="run-plan-panel">{body}'
            f'<span class="status-error">&#10007; Cannot run: earlier stages have no '
            f"saved output ({_esc(names)}).</span></div>"
        )

    warnings: list[str] = []
    if plan.n_external_rows:
        warnings.append(f"{plan.n_external_rows} row(s) will call an external service.")
    if plan.n_unknown_rows:
        warnings.append(
            f"{plan.n_unknown_rows} row(s) call functions that do not declare whether they "
            "use an external service."
        )
    if plan.uncounted_external_stages:
        warnings.append(
            "Uncounted rows may also call an external service in: "
            + ", ".join(plan.uncounted_external_stages)
            + "."
        )
    warnings += [
        f"{stage.id}/{warning}." for stage in plan.run_stages for warning in stage.compute_warnings
    ]
    warnings += [
        f"{stage.id}/{kept_rows_warning(button.field, button.kept)}."
        for stage in plan.run_stages
        for button in stage.buttons
        if button.kept
    ]
    for stage_id, by_field in plan.unregistered_functions.items():
        for field, functions in by_field.items():
            warnings.append(
                f"{stage_id}/{field} calls {', '.join(functions)}, not registered under "
                "the selected compute profile; every row would fail."
            )
    warn_html = "".join(f'<p class="run-warning">{_esc(w)}</p>' for w in warnings)
    n_stages = len(plan.run_stages)
    start_route = _esc(_route(name, "start"))
    return (
        f'<div class="run-plan-panel">{body}{warn_html}'
        f'<button type="button" class="widget-button run-confirm" '
        f'hx-post="{start_route}" hx-target="closest .run-panel" '
        f'hx-swap="innerHTML" hx-disabled-elt="this">Run {n_stages} stage(s)</button> '
        f'<button type="button" class="widget-button run-cancel" '
        f'onclick="this.closest(\'.run-panel\').innerHTML=\'\'">Cancel</button>'
        f"</div>"
    )


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run-{stamp}-web-{secrets.token_hex(3)}"


def _run_log_path(root: Path, run_id: str) -> Path:
    return root / ".referia-run" / f"{run_id}.log"


def _request_user(request: Request) -> str | None:
    """Who is using the page: the server's local identity until sessions exist (CIP-0038)."""
    return local_identity()


def _run_command(request: Request, root: Path, settings: dict, run_id: str) -> list[str]:
    cmd = [
        sys.executable, "-m", "referia.cli", "run",
        "--root", str(root),
        "--yes",
        "--entry-point", "web",
        "--run-id", run_id,
    ]
    launcher = _request_user(request)
    if launcher:
        # One argument, so that a name starting with "-" is not read as an option.
        cmd.append(f"--launched-by={launcher}")
    if settings["to"]:
        cmd += ["--to", settings["to"]]
    if settings["from_stage"]:
        cmd += ["--from", settings["from_stage"]]
    if settings["only"]:
        cmd += ["--only", settings["only"]]
    if settings["refresh"]:
        cmd.append("--refresh")
    if settings["allow_partial"]:
        cmd.append("--allow-partial")
    state = request.app.state
    profile = getattr(state, "compute_profile", None)
    if profile:
        cmd += ["--compute-profile", str(profile)]
    for path in getattr(state, "explicit_candidate_paths", None) or []:
        cmd += ["--candidate-path", str(path)]
    return cmd


def spawn_run_process(cmd: list[str], log_path: Path) -> subprocess.Popen:
    """Start *cmd* detached from the request, writing its output to *log_path*."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log_file:
        return subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=os.environ.copy(),
        )


def _processes(request: Request) -> dict[str, subprocess.Popen]:
    procs = getattr(request.app.state, "pipeline_processes", None)
    if procs is None:
        procs = {}
        request.app.state.pipeline_processes = procs
    return procs


def _poll_attrs(name: str, run_id: str) -> str:
    status_route = _esc(_route(name, "status"))
    return (
        f'hx-post="{status_route}" hx-trigger="every 2s" '
        f'hx-vals=\'{{"run_id": "{_esc(run_id)}"}}\' hx-swap="outerHTML"'
    )


def _log_tail(root: Path, run_id: str) -> str:
    try:
        lines = _run_log_path(root, run_id).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(lines.splitlines()[-_LOG_TAIL_LINES:])


_PLAN_ERROR_HTML = (
    '<span class="status-error">&#10007; Could not plan the run. Check the '
    "RunButton settings (to, from, only, root); details are in the server log, "
    "or run <code>referia run --dry-run</code> in the study.</span>"
)


def _known_run_id(request: Request, root: Path, requested: str) -> str | None:
    """Return the server's own copy of ``requested`` if this study knows the run.

    The id reaches HTML and the log path, so a value from the request is never
    used directly: only ids this server started or the status file records.
    """
    status = read_run_status(root) or {}
    candidates = [str(status["run_id"])] if status.get("run_id") else []
    candidates.extend(_processes(request))
    for run_id in candidates:
        if run_id == requested:
            return run_id
    return None


def _old_rows_html(root: Path, run_id: str) -> str:
    """Warn about rows that the run cleared, kept or left marked, from its run.yml."""
    record = RunRecord.load(root, run_id)
    if record is None:
        return ""
    notes = []
    for stage in record.data.get("stages") or []:
        for button in (stage.get("buttons") or []) if isinstance(stage, dict) else []:
            name = f"{stage.get('id')}/{button.get('field')}"
            for key, text in (
                ("rows_cleared", "cleared, because the input is now empty"),
                ("rows_kept", "have a result but no input; the result was kept"),
                ("rows_still_marked", "still marked out of date"),
            ):
                if button.get(key):
                    notes.append(f"{name}: {int(button[key])} row(s) {text}.")
    return "".join(f'<p class="run-warning">{_esc(note)}</p>' for note in notes)


def _failed_checks_html(root: Path, run_id: str) -> str:
    """List the run's checks that did not pass, from its run.yml (CIP-0030)."""
    record = RunRecord.load(root, run_id)
    if record is None:
        return ""
    items = "".join(
        render_check_items([c for c in stage.get("checks") or [] if is_failed(c)], stage=stage.get("id"))
        for stage in record.data.get("stages") or []
        if isinstance(stage, dict)
    )
    if not items:
        return ""
    return f'<p>Checks that did not pass:</p><ul class="run-checks">{items}</ul>'


def _stop_button(name: str, run_id: str, mode: str) -> str:
    stop_route = _esc(_route(name, "stop"))
    label = "Stop now" if mode == "now" else "Stop after batch"
    confirm = (
        ' hx-confirm="Stop now? The rows in the current batch are lost; '
        'earlier batches are kept."'
        if mode == "now" else ""
    )
    return (
        f'<button type="button" class="widget-button run-stop run-stop-{_esc(mode)}" '
        f'hx-post="{stop_route}" hx-target="closest .run-status" hx-swap="outerHTML" '
        f'hx-vals=\'{{"run_id": "{_esc(run_id)}", "mode": "{_esc(mode)}"}}\''
        f'{confirm} hx-disabled-elt="this">{label}</button>'
    )


def _seconds_since(stamp: Any) -> float | None:
    try:
        then = datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - then).total_seconds()


def _stop_controls_html(name: str, run_id: str, status: dict) -> str:
    stop = status.get("stop_requested") or {}
    mode = stop.get("mode")
    if mode == "now":
        note = "<p>Stopping…</p>"
        waited = _seconds_since(stop.get("requested_at"))
        if waited is not None and waited > _STOP_SLOW_SECONDS:
            note += (
                '<p class="run-warning">The run has not exited after '
                f"{int(waited)}s; check process {_esc(status.get('pid'))}.</p>"
            )
        return note
    if mode == "after_batch":
        return "<p>Stopping after this batch…</p>" + _stop_button(name, run_id, "now")
    return (
        '<p class="run-stop-controls">'
        + _stop_button(name, run_id, "after_batch") + " "
        + _stop_button(name, run_id, "now")
        + "</p>"
    )


def _status_html(request: Request, root: Path, name: str, run_id: str | None) -> str:
    if run_id is None:
        return (
            '<div class="run-status"><span class="status-error">&#10007; '
            "Run did not start.</span></div>"
        )
    status = read_run_status(root)
    if not status or status.get("run_id") != run_id:
        proc = _processes(request).get(run_id)
        if proc is not None and proc.poll() is None:
            return (
                f'<div class="run-status" {_poll_attrs(name, run_id)}>'
                f"Starting run {_esc(run_id)}…</div>"
            )
        tail = _log_tail(root, run_id)
        tail_html = f"<pre class=\"run-log\">{_esc(tail)}</pre>" if tail else ""
        return (
            f'<div class="run-status"><span class="status-error">&#10007; Run '
            f"{_esc(run_id)} did not start.</span>{tail_html}</div>"
        )

    state = str(status.get("state") or "running")
    counts = status.get("stage_counts") or {}
    done = [
        f"{sid}: {c.get('n_ok', 0)} ok, {c.get('n_fail', 0)} failed"
        for sid, c in counts.items()
        if isinstance(c, dict)
    ]
    for sid in status.get("finished_stages") or []:
        if sid not in counts:
            done.append(f"{sid}: saved")
    done_html = "".join(f"<li>{_esc(d)}</li>" for d in done)
    lines = [f"<p>Run {_esc(run_id)}: {_esc(state)}</p>"]
    current = status.get("current_stage")
    if state not in _TERMINAL_STATES and current:
        progress = status.get("progress") or {}
        line = f"Running {current}"
        if progress.get("stage") == current:
            n_ok = int(progress.get("n_ok", 0))
            n_fail = int(progress.get("n_fail", 0))
            total = progress.get("n_total")
            line += f": {n_ok + n_fail}" + (f" of {total}" if total else "") + " row(s)"
            if n_fail:
                line += f", {n_fail} failed"
        lines.append(f"<p>{_esc(line)}</p>")
    if done_html:
        lines.append(f'<ul class="run-done">{done_html}</ul>')

    if state in _TERMINAL_STATES:
        _processes(request).pop(run_id, None)
        if status.get("error"):
            lines.append(f'<p class="status-error">{_esc(status["error"])}</p>')
        lines.append(_old_rows_html(root, run_id))
        lines.append(_failed_checks_html(root, run_id))
        lines.append('<a class="widget-button" href="">Reload page</a>')
        return f'<div class="run-status run-{_esc(state)}">{"".join(lines)}</div>'
    lines.append(_stop_controls_html(name, run_id, status))
    return f'<div class="run-status" {_poll_attrs(name, run_id)}>{"".join(lines)}</div>'


async def _plan_response(request: Request, reviewer: Any, name: str) -> HTMLResponse:
    spec = _run_button_spec(reviewer, name)
    name = run_button_name(spec)
    root = _study_root(request, reviewer, spec)
    try:
        plan = await run_in_threadpool(
            _plan, request, root, _run_settings(spec), count_rows=True
        )
    except PipelineRunError as exc:
        _log_route_error("Run plan", exc, name=name)
        return HTMLResponse(_PLAN_ERROR_HTML)
    except Exception as exc:
        _log_route_error("Run plan", exc, name=name)
        return HTMLResponse(_user_error_html("Run plan"))
    return HTMLResponse(_plan_html(plan, name))


async def _start_response(request: Request, reviewer: Any, name: str) -> HTMLResponse:
    spec = _run_button_spec(reviewer, name)
    name = run_button_name(spec)
    root = _study_root(request, reviewer, spec)
    active = read_active_run_lock(root)
    if active is not None:
        return HTMLResponse(
            f'<span class="status-error">&#10007; Run {_esc(active.get("run_id"))} '
            f"is already in progress.</span>"
        )
    settings = _run_settings(spec)
    try:
        plan = await run_in_threadpool(_plan, request, root, settings, count_rows=False)
    except PipelineRunError as exc:
        _log_route_error("Run start", exc, name=name)
        return HTMLResponse(_PLAN_ERROR_HTML)
    if plan.missing_ancestors:
        return HTMLResponse(_plan_html(plan, name))
    run_id = _new_run_id()
    try:
        proc = spawn_run_process(
            _run_command(request, root, settings, run_id), _run_log_path(root, run_id)
        )
    except Exception as exc:
        _log_route_error("Run start", exc, name=name)
        return HTMLResponse(_user_error_html("Run start"))
    _processes(request)[run_id] = proc
    return HTMLResponse(_status_html(request, root, name, run_id))


async def _status_response(request: Request, reviewer: Any, name: str) -> HTMLResponse:
    spec = _run_button_spec(reviewer, name)
    root = _study_root(request, reviewer, spec)
    form = await request.form()
    requested = str(form.get("run_id") or "")
    if not requested:
        raise HTTPException(status_code=400, detail="run_id required")
    run_id = _known_run_id(request, root, requested)
    return HTMLResponse(_status_html(request, root, run_button_name(spec), run_id))


async def _stop_response(request: Request, reviewer: Any, name: str) -> HTMLResponse:
    spec = _run_button_spec(reviewer, name)
    root = _study_root(request, reviewer, spec)
    form = await request.form()
    run_id = _known_run_id(request, root, str(form.get("run_id") or ""))
    if run_id is None:
        raise HTTPException(status_code=400, detail="Unknown run_id")
    mode = str(form.get("mode") or "after_batch")
    if mode not in STOP_MODES:
        raise HTTPException(status_code=400, detail="Unknown stop mode")
    if mode == "now":
        stop_run_now(
            root, run_id=run_id, process=_processes(request).get(run_id), source="run_button"
        )
    else:
        try:
            request_run_stop(root, run_id=run_id, source="run_button")
        except RunNotActiveError:
            pass
    return HTMLResponse(_status_html(request, root, run_button_name(spec), run_id))


@router.post("/run-pipeline/{name}/plan", response_class=HTMLResponse)
async def run_pipeline_plan(request: Request, name: str):
    return await _plan_response(request, _reviewer(request), name)


@router.post("/run-pipeline/{name}/start", response_class=HTMLResponse, dependencies=_FROM_OUR_PAGE)
async def run_pipeline_start(request: Request, name: str):
    return await _start_response(request, _reviewer(request), name)


@router.post("/run-pipeline/{name}/status", response_class=HTMLResponse)
async def run_pipeline_status(request: Request, name: str):
    return await _status_response(request, _reviewer(request), name)


@router.post("/run-pipeline/{name}/stop", response_class=HTMLResponse, dependencies=_FROM_OUR_PAGE)
async def run_pipeline_stop(request: Request, name: str):
    return await _stop_response(request, _reviewer(request), name)


@root_router.post("/{config_path:path}/run-pipeline/{name}/plan", response_class=HTMLResponse)
async def root_run_pipeline_plan(request: Request, config_path: str, name: str):
    return await _plan_response(request, _root_reviewer(request, config_path), name)


@root_router.post("/{config_path:path}/run-pipeline/{name}/start", response_class=HTMLResponse, dependencies=_FROM_OUR_PAGE)
async def root_run_pipeline_start(request: Request, config_path: str, name: str):
    return await _start_response(request, _root_reviewer(request, config_path), name)


@root_router.post("/{config_path:path}/run-pipeline/{name}/status", response_class=HTMLResponse)
async def root_run_pipeline_status(request: Request, config_path: str, name: str):
    return await _status_response(request, _root_reviewer(request, config_path), name)


@root_router.post("/{config_path:path}/run-pipeline/{name}/stop", response_class=HTMLResponse, dependencies=_FROM_OUR_PAGE)
async def root_run_pipeline_stop(request: Request, config_path: str, name: str):
    return await _stop_response(request, _root_reviewer(request, config_path), name)
