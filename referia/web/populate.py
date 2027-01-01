"""Helpers for PopulateButtons: lookup, counts, progress, status and run records.

The functions that run a populate and answer the request stay in
``referia.web.routes``, because they also render the panel (CIP-0040).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from referia.assess.row_records import write_stage_records
from referia.assess.run_record import SOURCE_PAGE, RunRecord, new_run_id
from referia.assess.runner import (
    count_empty_inputs as _count_empty_inputs,
    count_filled_target as _count_filled_target,
    flush_after_populate_batch,
)
from referia.web.render import (
    _populate_filled_key,
    _populate_skip_empty_field,
    iter_spec_leaves,
)
from referia.web.responses import _esc, _log_route_error
from referia.web.reviewers import _candidate_study_roots, _reviewer_config_file

log = logging.getLogger(__name__)


def _populate_button_target(spec: dict) -> str:
    """Return the effective write-target field for a PopulateButton spec.

    Handles both formats:
    * Simple: top-level ``field`` key.
    * Complex: ``args.target`` or ``args.compute.field``.

    ``args.target`` takes priority because the top-level ``field`` may be a
    button identifier.  When ``compute.field`` is a list, never return the
    list — fall back to the button id / first column.
    """
    args = spec.get("args", {})
    target = args.get("target")
    if target:
        return str(target)
    compute_field = args.get("compute", {}).get("field")
    if isinstance(compute_field, list):
        return str(spec.get("field") or (compute_field[0] if compute_field else ""))
    if compute_field:
        return str(compute_field)
    return str(spec.get("field") or "")


def _populate_button_route_key(spec: dict) -> str:
    """Match POST /populate/{key} to a button (prefer unique button ``field``)."""
    own = spec.get("field")
    if own:
        return str(own)
    return _populate_button_target(spec)


def _find_populate_spec(reviewer, field: str) -> dict | None:
    """Return the PopulateButton for *field* (button id or write target).

    Prefer an exact match on the button's own ``field`` so Propose / Undo can
    share a multi-output write target.  Fall back to write-target match for
    simple YAML where ``field`` is the populate column.
    """
    key = str(field)
    by_id = None
    by_target = None
    for spec in reviewer.get_widget_specs():
        if spec.get("type") != "PopulateButton":
            continue
        if _populate_button_route_key(spec) == key:
            by_id = spec
            break
        if by_target is None and _populate_button_target(spec) == key:
            by_target = spec
    return by_id or by_target


def _populate_status_html(
    reviewer, updated_cols: list[str], button_field: str = ""
) -> str:
    """Human-readable status after a multi-output populate (e.g. Propose split)."""
    key = str(button_field or "")
    if "reset" in key.lower():
        try:
            keys = reviewer.get_value("topic_keys")
        except Exception:
            keys = None
        n = len(keys) if isinstance(keys, (list, tuple)) else 1
        return (
            f'<span class="status-ok">&#10003; Reset to k={_esc(str(n))} seed.'
            f"</span>"
        )
    pending = None
    if "pending_proposal" in updated_cols:
        try:
            pending = reviewer.get_value("pending_proposal")
        except Exception:
            pending = None
    if isinstance(pending, dict) and pending.get("kind") == "split":
        k0 = pending.get("k_before")
        k1 = pending.get("k_after")
        focus = pending.get("focus") or "?"
        parent = pending.get("parent") or "?"
        # Propose always rewrites topic_keys; Name-only relabels while pending.
        # Propose+name (non-stub) also rewrites topic_labels in the same click.
        try:
            labels = reviewer.get_value("topic_labels") or {}
        except Exception:
            labels = {}
        children = list(pending.get("children") or [])
        named = [
            str(labels.get(str(c), c)) if isinstance(labels, dict) else str(c)
            for c in children
        ]
        from referia.assess.compute.topic_naming import _is_provisional_label

        all_named = bool(named) and not any(
            _is_provisional_label(lab, children[i] if i < len(children) else None)
            for i, lab in enumerate(named)
        )
        if all_named and "topic_labels" in updated_cols:
            preview = ", ".join(_esc(x) for x in named[:4])
            if len(named) > 4:
                preview += ", …"
            verb = (
                "Split proposed and named"
                if "topic_keys" in updated_cols
                else "Named pending children"
            )
            return (
                f'<span class="status-ok">&#10003; {verb}: '
                f"{preview}. Confirm to seal or Undo to reject.</span>"
            )
        return (
            f'<span class="status-ok">&#10003; Split proposed: '
            f"{_esc(str(parent))} → k={_esc(str(k0))}→{_esc(str(k1))}, "
            f"focus={_esc(str(focus))}. Confirm to seal or Undo to reject.</span>"
        )
    if "pending_proposal" in updated_cols:
        try:
            still = reviewer.get_value("pending_proposal")
        except Exception:
            still = "x"
        if still in (None, "", {}):
            try:
                keys = reviewer.get_value("topic_keys")
            except Exception:
                keys = None
            n = len(keys) if isinstance(keys, (list, tuple)) else "?"
            # Undo restores catalogue columns; Confirm only swaps planes and
            # clears pending/undo. Both update uq_spec — do not key off that.
            if "topic_keys" in updated_cols or "responsibilities" in updated_cols:
                return (
                    f'<span class="status-ok">&#10003; Split rejected '
                    f"— restored (k={_esc(str(n))}).</span>"
                )
            return (
                f'<span class="status-ok">&#10003; Split sealed '
                f"(k={_esc(str(n))}).</span>"
            )
    return '<span class="status-ok">&#10003; Populated</span>'


def _populate_empty_counts(reviewer, specs, working: list) -> dict[str, int]:
    """``route_key → empty-input count`` for PopulateButtons with ``skip_empty``."""
    counts: dict[str, int] = {}
    for spec in iter_spec_leaves(specs):
        if not isinstance(spec, dict) or spec.get("type") != "PopulateButton":
            continue
        key = _populate_button_route_key(spec)
        input_col = _populate_skip_empty_field(spec)
        if not key or not input_col:
            continue
        counts[key] = _count_empty_inputs(
            reviewer, _populate_button_target(spec), input_col, working, spec
        )
    return counts


def _populate_filled_counts(reviewer, specs, working: list) -> dict[str, int]:
    """``route_key → filled count`` for PopulateButtons in *specs*."""
    counts: dict[str, int] = {}
    by_target: dict[tuple[str, str], int | None] = {}
    for spec in iter_spec_leaves(specs):
        if not isinstance(spec, dict) or spec.get("type") != "PopulateButton":
            continue
        key = _populate_button_route_key(spec)
        target = _populate_button_target(spec)
        if not key or not target:
            continue
        filled_key = _populate_filled_key(spec)
        cache_key = (target, filled_key)
        if cache_key not in by_target:
            by_target[cache_key] = _count_filled_target(
                reviewer, target, working, spec
            )
        filled = by_target[cache_key]
        if filled is not None:
            counts[key] = filled
    return counts


def _working_index_list(reviewer) -> list:
    try:
        return list(reviewer.working_indices())
    except Exception:
        return list(reviewer.index_list())


def _populate_paused_fields(reviewer) -> set:
    paused = getattr(reviewer, "_populate_paused_fields", None)
    if paused is None:
        paused = set()
        try:
            reviewer._populate_paused_fields = paused
        except Exception:
            pass
    return paused if isinstance(paused, set) else set()


def _set_populate_paused(reviewer, field: str, paused: bool) -> None:
    fields = _populate_paused_fields(reviewer)
    key = str(field)
    if paused:
        fields.add(key)
    else:
        fields.discard(key)
    try:
        reviewer._populate_paused_fields = fields
    except Exception:
        pass


def _populate_progress(reviewer) -> dict:
    store = getattr(reviewer, "_populate_progress", None)
    if store is None:
        store = {}
        try:
            reviewer._populate_progress = store
        except Exception:
            return {}
    return store if isinstance(store, dict) else {}


def _remember_populate_progress(reviewer, field: str, counts: dict) -> None:
    store = _populate_progress(reviewer)
    store[str(field)] = dict(counts)
    try:
        reviewer._populate_progress = store
    except Exception:
        pass


def _is_singleton_output_reviewer(reviewer) -> bool:
    """True when ``reviewer`` writes to a singleton ``output`` reduction store."""
    import pandas as pd

    data = getattr(reviewer, "_data", None)
    stores = getattr(data, "_d", None)
    return isinstance(stores, dict) and isinstance(stores.get("output"), pd.Series)


def _flush_after_populate_batch(reviewer, target: str | None = None) -> bool:
    """CIP-001D flush so a batch is on disk before the next POST."""
    return flush_after_populate_batch(
        reviewer,
        target=target,
        on_error=lambda exc, tgt: _log_route_error(
            "Populate all batch flush", exc, target=tgt
        ),
    )


def _page_run_target(request, reviewer) -> tuple[Path, str, str | None] | None:
    """Return ``(study_root, stage_id, config_path)`` for a page run summary."""
    config_file = _reviewer_config_file(reviewer)
    app_state = getattr(getattr(request, "app", None), "state", None)
    roots = _candidate_study_roots(app_state, config_file, reviewer)
    if not roots:
        return None
    root = roots[0]
    if config_file is None:
        return root, "page", None
    try:
        stage_id = config_file.resolve().relative_to(root).as_posix()
    except ValueError:
        stage_id = config_file.name
    return root, stage_id, str(config_file)


def _records_stage_id(stage_id: str) -> str:
    """Pipeline stage id for a page's config path (``embed.md`` -> ``embed``)."""
    return Path(stage_id).with_suffix("").as_posix()


def _queue_page_row_records(reviewer, records: list, run_id: str | None) -> None:
    """Hold a page press's row records until the page next saves."""
    if not records:
        return
    pending = getattr(reviewer, "_pending_row_records", None)
    if not isinstance(pending, list):
        pending = []
    pending.append((run_id or "", list(records)))
    try:
        reviewer._pending_row_records = pending
    except Exception:
        pass


def _write_page_row_records(request, reviewer, records: Sequence = (), run_id: str | None = None) -> None:
    """Write queued page records plus *records* to ``_runs/records/<stage>.parquet``.

    Call only after the page's data has been saved to disk.
    """
    pending = getattr(reviewer, "_pending_row_records", None)
    batches = list(pending) if isinstance(pending, list) else []
    if records:
        batches.append((run_id or "", list(records)))
    if not batches:
        return
    try:
        reviewer._pending_row_records = []
    except Exception:
        pass
    try:
        target = _page_run_target(request, reviewer)
        if target is None:
            return
        root, stage_id, _path = target
        for rid, recs in batches:
            write_stage_records(root, _records_stage_id(stage_id), recs, rid)
    except Exception as exc:
        log.warning("Could not write page row records: %s", exc)


def _page_date_text(reviewer) -> str | None:
    """The page's date as ``run.yml`` holds it, or ``None`` if it has none."""
    page_date = getattr(reviewer, "run_date", None)
    return page_date.isoformat() if isinstance(page_date, date) else None


def _new_page_record(root, stage_id, path, reviewer) -> RunRecord:
    """A record, not yet written, of a run started from this page with its date."""
    text = _page_date_text(reviewer)
    record = RunRecord(
        root, new_run_id(), SOURCE_PAGE, run_date=reviewer.run_date if text else None
    )
    record.stage_started(stage_id, path, write=False)
    record.stage_parameters(stage_id, reviewer, write=False)
    record.stage_run_date(stage_id, reviewer, write=False)
    return record


def _record_page_populate(
    request, reviewer, field: str, *, ok: bool, error: str | None = None, cleared: bool = False
) -> str | None:
    """Write a one-row ``_runs/<run_id>/run.yml`` for a single page populate; return its run id."""
    try:
        target = _page_run_target(request, reviewer)
        if target is None:
            return None
        root, stage_id, path = target
        record = _new_page_record(root, stage_id, path, reviewer)
        record.stage_code(stage_id, reviewer, write=False)
        record.button_counts(
            stage_id, field, total=1, ok=int(ok and not cleared), failed=int(not ok),
            cleared=int(cleared), write=False,
        )
        if ok:
            record.stage_saved(stage_id, write=False)
        record.finish("completed" if ok else "failed", error)
        return record.run_id
    except Exception as exc:
        log.warning("Could not record page populate run for %r: %s", field, exc)
        return None


def _record_page_populate_all(
    request,
    reviewer,
    field: str,
    remembered: dict,
    *,
    paused: bool,
    n_ok: int = 0,
    n_fail: int = 0,
    n_skipped: int = 0,
    n_total: int = 0,
    n_cleared: int = 0,
    n_kept: int = 0,
    saved_ok: bool = True,
    final: bool = False,
) -> dict:
    """Update the chain's run summary; return the run keys for ``_populate_progress``."""
    prior = remembered if remembered.get("run_open") else {}
    keys = {
        "run_id": prior.get("run_id") or remembered.get("run_id"),
        "run_open": bool(prior),
        "run_ok": int(prior.get("run_ok", 0) or 0),
        "run_fail": int(prior.get("run_fail", 0) or 0),
    }
    try:
        target = _page_run_target(request, reviewer)
        if target is None:
            return keys
        root, stage_id, path = target
        record = RunRecord.load(root, prior["run_id"]) if prior.get("run_id") else None
        if paused:
            if record is not None:
                record.finish("stopped")
            keys["run_open"] = False
            return keys
        if record is not None and record.data.get("run_date") != _page_date_text(reviewer):
            # The page was reloaded on a new day part-way. A run has one date.
            record.finish("stopped", "the page's date changed; continued as a new run")
            record = None
        if record is None:
            keys["run_ok"] = keys["run_fail"] = 0
            record = _new_page_record(root, stage_id, path, reviewer)
        record.stage_code(stage_id, reviewer, write=False)
        prior_ok = keys["run_ok"]
        keys["run_id"] = record.run_id
        keys["run_ok"] = prior_ok + int(n_ok)
        keys["run_fail"] += int(n_fail)
        record.button_counts(
            stage_id,
            field,
            total=n_total,
            ok=keys["run_ok"],
            failed=keys["run_fail"],
            skipped=max(0, int(n_skipped) - prior_ok - int(n_cleared)),
            cleared=n_cleared,
            kept=n_kept,
            write=False,
        )
        if saved_ok and (n_ok or n_fail or n_cleared):
            record.stage_saved(stage_id, write=False)
        if not saved_ok:
            record.finish("failed", "batch not saved")
            keys["run_open"] = False
        elif final:
            if keys["run_fail"] == 0:
                state = "completed"
            elif keys["run_ok"] > 0:
                state = "partial"
            else:
                state = "failed"
            record.finish(state)
            keys["run_open"] = False
        else:
            record.write()
            keys["run_open"] = True
    except Exception as exc:
        log.warning("Could not record populate-all run for %r: %s", field, exc)
    return keys


_KEPT_RESULT_REASON = "no check marked it out of date"


def _empty_input_notes_html(n_cleared: int, n_kept: int) -> str:
    """Say how many results were cleared, or kept, because their input is empty."""
    notes = ""
    if n_cleared:
        notes += (
            f'<span class="status-ok">{int(n_cleared)} cleared: the input is now empty.</span>'
        )
    if n_kept:
        notes += (
            f'<span class="status-warning">{int(n_kept)} row(s) have a result but no input, '
            f"and it is kept because {_KEPT_RESULT_REASON}.</span>"
        )
    return notes
