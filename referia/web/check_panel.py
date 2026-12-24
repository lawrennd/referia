"""HTML for stage check results (CIP-0030 Part 3)."""

from __future__ import annotations

import html
from typing import Any, Iterable, Mapping


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def check_status(check: Mapping[str, Any]) -> str:
    """``passed``, ``accepted``, ``failed`` (an ``on_fail: stop`` check) or ``warning``."""
    if check.get("passed"):
        return "passed"
    if check.get("accepted"):
        return "accepted"
    return "failed" if check.get("on_fail") == "stop" else "warning"


def is_failed(check: Mapping[str, Any]) -> bool:
    return not check.get("passed")


def render_check_items(checks: Iterable[Mapping[str, Any]], *, stage: str | None = None) -> str:
    """``<li>`` per check: status, measured value, problems and any reason."""
    items = []
    for c in checks:
        status = check_status(c)
        label = f"{stage}: " if stage else ""
        text = f"{label}{c.get('name')} {status}: {c.get('measure')} = {c.get('value')}"
        if c.get("problems"):
            text += " (" + "; ".join(map(str, c["problems"])) + ")"
        if c.get("accepted"):
            text += f" Reason: {c['accepted']}"
        if c.get("note"):
            text += f" [{c['note']}]"
        items.append(f'<li class="check-{status}">{_esc(text)}</li>')
    return "".join(items)


def render_stage_checks_panel(latest: Mapping[str, Any] | None) -> str:
    """Panel listing a stage's checks from its latest checked run; empty without one."""
    if not latest or not latest.get("checks"):
        return ""
    checks = list(latest["checks"])
    n_failed = sum(1 for c in checks if is_failed(c))
    heading = (
        f"Checks: all {len(checks)} passed"
        if not n_failed
        else f"Checks: {n_failed} of {len(checks)} did not pass"
    )
    run = f"run {latest.get('run_id')}"
    if latest.get("started_at"):
        run += f", {latest['started_at']}"
    if latest.get("accepted"):
        run += ", accepted"
    return (
        '<details class="stage-checks"'
        + (" open" if n_failed else "")
        + f"><summary>{_esc(heading)} <small>({_esc(run)})</small></summary>"
        + f'<ul class="stage-check-list">{render_check_items(checks)}</ul></details>'
    )
