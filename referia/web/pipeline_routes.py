"""The pipeline page: the state of every branch and stage of a study (CIP-0045).

``GET /_pipeline/{study}``
    The page. ``{study}`` is a folder under the served root, and is empty for
    the root itself.

``POST /_pipeline/{study}/state``
    ``part=progress``: the runs in progress, which the page asks for every few
    seconds. ``part=results``: the grid and graph, worked out in a separate
    process because that can take seconds.

``POST /_pipeline/{study}/stop``
    Ask one branch's run to stop. Needs the page's token.

Nothing here starts a run or changes a result.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from referia.assess.branch_graph import branch_graph
from referia.assess.pipeline_state import (
    STATE_LABELS,
    branch_folders,
    pipeline_progress,
    rerun_command,
)
from referia.assess.runner import (
    RUN_MARKER_FILENAME,
    STOP_MODES,
    RunNotActiveError,
    request_run_stop,
    stop_run_now,
)
from referia.assess.variants import VariantError, load_study_stages, refuse_variant_study
from referia.web.page_token import require_page_token
from referia.web.path_safety import PathOutsideRootError, safe_path_under_root
from referia.web.run_routes import _processes, _seconds_since, _STOP_SLOW_SECONDS
from referia.web.state_worker import StateError

root_router = APIRouter()

_BUSY_SECONDS = 2
_IDLE_SECONDS = 15

# In the grid's words, what each state means.
_MEANINGS = {
    "running": "This stage is running now.",
    "queued": "A run in progress will reach this stage.",
    "not_applicable": "This branch has no result for this stage.",
    "shared": "This branch uses the primary run's result.",
    "failed": "The last run of this stage did not finish, or a check stopped it.",
    "stopped": "The last run of this stage was stopped.",
    "not_run": "There is no result yet.",
    "out_of_date": "Something this result was made from has changed.",
    "upstream_out_of_date": "Its own inputs match, but it follows a stage that is out of date.",
    "reused": "This branch uses another variant's result.",
    "current": "Everything recorded about its inputs still matches.",
    "saved": "There is a result, but referia cannot tell whether it is current.",
}

# Sizes of the graph, in SVG units.
_NODE_W, _NODE_H, _GAP_X, _GAP_Y, _HEAD_H = 190, 60, 56, 12, 40


def _study_folder(request: Request, study: str) -> Path:
    try:
        folder = safe_path_under_root(request.app.state.root, study)
    except PathOutsideRootError:
        raise HTTPException(status_code=404, detail="No such study") from None
    if not folder.is_dir():
        raise HTTPException(status_code=404, detail="No such study")
    return folder


def has_pipeline(folder: str | Path) -> bool:
    """True when *folder* is a study, not a variant of one, with a stage that can be run."""
    try:
        refuse_variant_study(Path(folder))
        metas = load_study_stages(folder).metas.values()
    except (VariantError, OSError, ValueError):
        return False
    return any(entry["meta"].get("execute") for entry in metas)


def pipeline_url(study: str = "") -> str:
    """Address of the pipeline page of the study at *study* under the served root."""
    clean = study.strip("/")
    return f"/_pipeline/{quote(clean)}" if clean else "/_pipeline"


def _render(request: Request, template: str, context: dict[str, Any], **kw: Any) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, **kw)


def _stop_state(run: dict[str, Any]) -> dict[str, Any]:
    stop = run.get("stop_requested") or {}
    waited = _seconds_since(stop.get("requested_at")) if stop.get("mode") == "now" else None
    return {
        "mode": stop.get("mode"),
        "slow": int(waited) if waited is not None and waited > _STOP_SLOW_SECONDS else None,
    }


def _rows_text(progress: dict[str, Any] | None) -> str:
    progress = progress or {}
    n_ok, n_fail = int(progress.get("n_ok") or 0), int(progress.get("n_fail") or 0)
    total = progress.get("n_total")
    if not total and not n_ok + n_fail:
        return ""
    text = f"{n_ok + n_fail}" + (f" of {total}" if total else "") + " rows"
    return text + (f", {n_fail} failed" if n_fail else "")


def _what_changed(folder: Path, runs: list[dict[str, Any]]) -> str:
    """A value that differs once a run starts, moves to another stage, saves one or ends."""
    parts = [f"{r['branch']}:{r['run_id']}:{r['state']}:{r['current_stage']}" for r in runs]
    for name, place in branch_folders(folder).items():
        try:
            parts.append(f"{name}:{(place / '.referia-run' / RUN_MARKER_FILENAME).stat().st_mtime_ns}")
        except OSError:
            continue  # nothing has been saved by a run here
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _progress_context(request: Request, folder: Path, study: str) -> dict[str, Any]:
    for process in list(_processes(request).values()):
        process.poll()  # one that was killed counts as alive until its end is read
    runs = pipeline_progress(folder)
    active = any(run["state"] == "running" for run in runs)
    return {
        "url": pipeline_url(study),
        "runs": [{**r, "rows": _rows_text(r["progress"]), "stop": _stop_state(r)} for r in runs],
        "every": _BUSY_SECONDS if active else _IDLE_SECONDS,
        "seen": _what_changed(folder, runs),
    }


def _stage_urls(request: Request, folder: Path, state: dict[str, Any]) -> dict[str, str]:
    """The page of each stage that this server has one for."""
    tree = getattr(request.app.state, "permalink_tree", None)
    if tree is None:
        return {}  # folders with a _referia.yml have pages here, not stage files
    pages = {entry.path.resolve(): permalink for permalink, entry in tree.items()}
    found = {s["id"]: pages.get((folder / s["path"]).resolve()) for s in state["stages"]}
    return {sid: url for sid, url in found.items() if url}


def _short(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


def _drawing(graph: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    """Where to draw each node, line and heading of *graph*."""
    def x(column: int) -> int:
        return column * (_NODE_W + _GAP_X) + 1

    def y(row: int) -> int:
        return _HEAD_H + row * (_NODE_H + _GAP_Y) + 1

    at = {n["id"]: n for n in graph["nodes"]}
    lines = []
    for edge in graph["edges"]:
        a, b = at[edge["from"]], at[edge["to"]]
        x1, y1 = x(a["column"]) + _NODE_W, y(a["row"]) + _NODE_H // 2
        x2, y2 = x(b["column"]), y(b["row"]) + _NODE_H // 2
        turn = x2 - _GAP_X // 2
        lines.append(f"M{x1} {y1}H{x2}" if y1 == y2 else f"M{x1} {y1}H{turn}V{y2}H{x2}")
    rows = {b["name"]: i for i, b in enumerate(state["branches"])}
    columns = {s["id"]: i for i, s in enumerate(state["stages"])}
    nodes = []
    for node in graph["nodes"]:
        label = STATE_LABELS[node["state"]]
        target = None
        settings = ", ".join(f"{k} = {v}" for k, v in node["settings"].items())
        if node["branches"]:
            title = f"{len(node['branches'])} branches"
            words = ", ".join(f"{n} {STATE_LABELS[s]}" for s, n in node["counts"].items())
        else:
            title = node["branch"] + (f", {settings}" if settings else "")
            words = label if node["count"] == node["total"] else (
                f"{node['count']} of {node['total']} {label}"
            )
            first = next(
                (s["id"] for s in node["stages"] if s["state"] == node["state"]),
                node["stages"][0]["id"],
            )
            target = f"{rows[node['branch']]}-{columns[first]}"
        detail = ", ".join(s["id"] for s in node["stages"]) or ", ".join(node["branches"])
        nodes.append({
            "x": x(node["column"]), "y": y(node["row"]), "state": node["state"],
            "name": _short(node["branch"] or title, 25), "settings": _short(settings, 29),
            "words": words, "full": f"{title}: {words}. {detail}", "target": target,
        })
    heads = [
        {"x": x(i), "text": c[0] if len(c) == 1 else f"{c[0]} to", "more": c[-1] if len(c) > 1 else ""}
        for i, c in enumerate(graph["columns"])
    ]
    return {
        "width": x(len(graph["columns"])) - _GAP_X + 1,
        "height": y(graph["n_rows"]) - _GAP_Y + 1,
        "node_w": _NODE_W, "node_h": _NODE_H,
        "lines": lines, "nodes": nodes, "heads": heads,
    }


@root_router.get("/variants")
async def variants_page(request: Request):
    """The page that this one replaced (CIP-0032)."""
    return RedirectResponse(url=pipeline_url())


@root_router.get("/_pipeline", response_class=HTMLResponse)
@root_router.get("/_pipeline/{study:path}", response_class=HTMLResponse)
async def pipeline_page(request: Request, study: str = ""):
    folder = _study_folder(request, study)
    context = {
        "study": folder.name, "url": pipeline_url(study),
        "cache_bust": request.app.state.start_time, "variant": False,
    }
    try:
        refuse_variant_study(folder)
    except VariantError:
        return _render(request, "pipeline.html", {**context, "variant": True})
    try:
        stages = (await run_in_threadpool(load_study_stages, folder)).order
    except (VariantError, OSError, ValueError):
        stages = ["unreadable"]  # the results say what is wrong
    if not stages:
        raise HTTPException(status_code=404, detail="No pipeline stages in this folder")
    progress = await run_in_threadpool(_progress_context, request, folder, study)
    return _render(request, "pipeline.html", {**context, **progress})


@root_router.post("/_pipeline/state", response_class=HTMLResponse)
@root_router.post("/_pipeline/{study:path}/state", response_class=HTMLResponse)
async def pipeline_page_state(request: Request, study: str = ""):
    folder = _study_folder(request, study)
    form = await request.form()
    part = str(form.get("part") or "progress")
    if part == "progress":
        context = await run_in_threadpool(_progress_context, request, folder, study)
        changed = str(form.get("seen") or "") != context["seen"]
        headers = {"HX-Trigger": "pipeline-changed"} if changed else None
        return _render(request, "pipeline_progress.html", context, headers=headers)
    if part != "results":
        raise HTTPException(status_code=400, detail="Unknown part")
    try:
        state = await run_in_threadpool(request.app.state.state_worker.state, str(folder))
    except StateError as exc:
        # Say which study by its name only: the page need not show where it is kept.
        error = str(exc).replace(str(folder), folder.name)
        return _render(request, "pipeline_results.html", {"error": error})
    return _render(request, "pipeline_results.html", {
        "error": None,
        "state": state,
        "labels": STATE_LABELS,
        "meanings": _MEANINGS,
        "urls": _stage_urls(request, folder, state),
        "advice": {b["name"]: rerun_command(b) for b in state["branches"]},
        "graph": _drawing(branch_graph(state), state),
    })


@root_router.post(
    "/_pipeline/stop", response_class=HTMLResponse, dependencies=[Depends(require_page_token)]
)
@root_router.post(
    "/_pipeline/{study:path}/stop",
    response_class=HTMLResponse,
    dependencies=[Depends(require_page_token)],
)
async def pipeline_page_stop(request: Request, study: str = ""):
    """Ask a run to stop after its batch, or now. One that has ended is left alone."""
    folder = _study_folder(request, study)
    form = await request.form()
    mode = str(form.get("mode") or "after_batch")
    if mode not in STOP_MODES:
        raise HTTPException(status_code=400, detail="Unknown stop mode")
    place = branch_folders(folder).get(str(form.get("branch") or ""))
    if place is None:
        raise HTTPException(status_code=400, detail="Unknown branch")
    run_id = str(form.get("run_id") or "")
    if not run_id:
        raise HTTPException(status_code=400, detail="run_id required")
    if mode == "now":
        stop_run_now(
            place, run_id=run_id, process=_processes(request).get(run_id), source="pipeline_page"
        )
    else:
        try:
            request_run_stop(place, run_id=run_id, source="pipeline_page")
        except RunNotActiveError:
            pass
    context = await run_in_threadpool(_progress_context, request, folder, study)
    return _render(request, "pipeline_progress.html", context)
