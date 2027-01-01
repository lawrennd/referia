"""Pipeline manifest + multiverse axis selection helpers (CIP-0023 / 0024).

Option B (default): discover stages and edges from declared interface
stores on referia frontmatter (``discover_pipeline_edges``).

Optional ``pipeline.yml`` overlay supplies titles, permalinks, and
per-knob cost / paper-axis metadata for the multiverse picker — not the
graph topology. Option A (handwritten edges) remains a fallback when
discovery finds nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

__all__ = [
    "COST_CLASSES",
    "PAPER_AXES",
    "WRITE_STORE_ROLES",
    "READ_STORE_ROLES",
    "compose_pipeline_manifest",
    "discover_pipeline_edges",
    "expand_stage_selection",
    "load_pipeline_manifest",
    "pipeline_dag_figure",
    "pipeline_stage_params_md",
    "resolve_active_paper_axes",
    "selection_cost_gate",
    "study_root_from_info_dir",
]

# CIP-0024 Option B: interface keys that write / read products.
WRITE_STORE_ROLES = frozenset({"output", "pack"})
READ_STORE_ROLES = frozenset(
    {
        "input",
        "data",
        "constants",
        "grounds",
        "phrases",
        "turns",
        "chunks",
        "codebook",
        "roster",
        "grain",
        "scores",
        "documents",
    }
)

COST_CLASSES = frozenset({"aggregate", "refit", "llm", "display"})

# Phase 1 paper axes → levels consumed by run_analysis_multiverse.
PAPER_AXES = (
    "definitions",
    "weightings",
    "exclusions",
    "thresholds",
    "rounds",
)


def _as_mapping(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return dict(raw)
    raise ValueError("pipeline manifest must be a mapping")


def study_root_from_info_dir(
    info: str | Path | None,
    *,
    iface_directory: str | Path | None = None,
) -> Path | None:
    """Study root that holds referia ``*.md`` stages.

    Prefer the interface directory (page / repo root). Fall back from a
    corpus info dir such as ``_data/corpus`` → parent of ``_data``.
    """
    if iface_directory:
        return Path(str(iface_directory))
    if info is None:
        return None
    path = Path(info)
    if path.name == "corpus" and path.parent.name == "_data":
        return path.parent.parent
    return path.parent


def _normalise_node(item: Mapping[str, Any]) -> dict[str, Any]:
    nid = str(item.get("id") or "").strip()
    if not nid:
        raise ValueError("node.id is required")
    knobs = []
    for knob in item.get("parameters") or []:
        if isinstance(knob, str):
            knobs.append(
                {
                    "key": knob,
                    "cost_class": "display",
                    "multiverse_eligible": False,
                }
            )
            continue
        if not isinstance(knob, Mapping):
            raise ValueError(f"node {nid}: parameter entries must be maps")
        key = str(knob.get("key") or "").strip()
        if not key:
            raise ValueError(f"node {nid}: parameter key required")
        cost = str(knob.get("cost_class") or "display").strip()
        if cost not in COST_CLASSES:
            raise ValueError(
                f"node {nid} key {key}: unknown cost_class {cost!r}"
            )
        knobs.append(
            {
                "key": key,
                "cost_class": cost,
                "multiverse_eligible": bool(
                    knob.get("multiverse_eligible", False)
                ),
                "paper_axis": knob.get("paper_axis"),
                "label": knob.get("label") or key,
            }
        )
    return {
        "id": nid,
        "permalink": str(item.get("permalink") or f"/{nid}/"),
        "title": str(item.get("title") or nid),
        "parameters_path": item.get("parameters_path"),
        "parameters": knobs,
    }


def _normalise_edges(
    edges_raw: Any, ids: set[str]
) -> list[dict[str, str]]:
    if not isinstance(edges_raw, list):
        raise ValueError("pipeline.edges must be a list")
    edges: list[dict[str, str]] = []
    for item in edges_raw:
        if not isinstance(item, Mapping):
            raise ValueError("each edge must be a mapping")
        frm = str(item.get("from") or "").strip()
        to = str(item.get("to") or "").strip()
        if frm not in ids or to not in ids:
            raise ValueError(f"edge {frm!r} → {to!r} references unknown node")
        edges.append(
            {
                "from": frm,
                "to": to,
                "via": str(item.get("via") or ""),
            }
        )
    return edges


def load_pipeline_manifest(
    path: str | Path | None = None,
    *,
    data: Mapping[str, Any] | None = None,
    allow_empty_nodes: bool = False,
) -> dict[str, Any]:
    """Load and validate a pipeline manifest.

    Returns a normalised dict with ``nodes`` (list) and ``edges`` (list).
    Set *allow_empty_nodes* when loading a parameter-only overlay for
    ``compose_pipeline_manifest``.
    """
    if data is None:
        if path is None:
            raise ValueError("path or data is required")
        text = Path(path).read_text(encoding="utf-8")
        data = yaml.safe_load(text)
    manifest = _as_mapping(data)
    nodes_raw = manifest.get("nodes") or []
    edges_raw = manifest.get("edges") or []
    if not isinstance(nodes_raw, list):
        raise ValueError("pipeline.nodes must be a list")
    if not nodes_raw and not allow_empty_nodes:
        raise ValueError("pipeline.nodes must be a non-empty list")

    nodes: list[dict[str, Any]] = []
    ids: set[str] = set()
    for item in nodes_raw:
        if not isinstance(item, Mapping):
            raise ValueError("each node must be a mapping")
        node = _normalise_node(item)
        nid = node["id"]
        if nid in ids:
            raise ValueError(f"duplicate node id {nid!r}")
        ids.add(nid)
        nodes.append(node)

    edges = _normalise_edges(edges_raw, ids)
    _assert_acyclic(ids, edges)
    return {"nodes": nodes, "edges": edges}


def compose_pipeline_manifest(
    root: str | Path | None = None,
    *,
    overlay: Mapping[str, Any] | None = None,
    overlay_path: str | Path | None = None,
    stages: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compose a DAG from declared stores, overlaying optional picker metadata.

    Discovery (CIP-0024 Option B) owns topology. An optional ``pipeline.yml``
    overlay owns titles / cost classes / paper axes for the multiverse UI.
    Falls back to a full Option A manifest when discovery finds no stages.
    """
    overlay_manifest: dict[str, Any] | None = None
    if overlay is not None or overlay_path is not None:
        overlay_manifest = load_pipeline_manifest(
            path=overlay_path,
            data=overlay,
            allow_empty_nodes=True,
        )

    discovered = None
    if stages is not None or root is not None:
        discovered = discover_pipeline_edges(root, stages=stages)

    if not discovered or not discovered.get("stages"):
        if overlay_manifest and overlay_manifest.get("nodes"):
            out = dict(overlay_manifest)
            out["source"] = "manifest"
            return out
        return {"nodes": [], "edges": [], "source": "empty"}

    by_id: dict[str, dict[str, Any]] = {}
    stage_metas = {
        str(s.get("id")): s
        for s in (stages or [])
        if isinstance(s, Mapping) and s.get("id")
    }
    if not stage_metas and root is not None:
        for s in _load_referia_stage_metas(Path(root)):
            stage_metas[str(s["id"])] = s

    for sid in discovered["stages"]:
        meta = (stage_metas.get(sid) or {}).get("meta") or {}
        title = str(meta.get("title") or sid)
        permalink = str(meta.get("permalink") or f"/{sid}/")
        by_id[sid] = {
            "id": sid,
            "title": title,
            "permalink": permalink,
            "parameters_path": None,
            "parameters": [],
        }

    if overlay_manifest:
        for node in overlay_manifest.get("nodes") or []:
            nid = node["id"]
            if nid in by_id:
                merged = dict(by_id[nid])
                merged.update(
                    {
                        "title": node.get("title") or merged["title"],
                        "permalink": node.get("permalink")
                        or merged["permalink"],
                        "parameters_path": node.get("parameters_path"),
                        "parameters": node.get("parameters") or [],
                    }
                )
                by_id[nid] = merged
            else:
                # Overlay-only stage (e.g. documented but no store edges yet).
                by_id[nid] = dict(node)

    for edge in discovered.get("edges") or []:
        for endpoint in (edge.get("from"), edge.get("to")):
            eid = str(endpoint or "")
            if eid and eid not in by_id:
                by_id[eid] = {
                    "id": eid,
                    "title": eid,
                    "permalink": f"/{eid}/",
                    "parameters_path": None,
                    "parameters": [],
                }

    ids = set(by_id)
    edges = _normalise_edges(
        [
            {
                "from": e["from"],
                "to": e["to"],
                "via": e.get("via") or "",
            }
            for e in discovered.get("edges") or []
        ],
        ids,
    )
    _assert_acyclic(ids, edges)
    # Stable order: discovered stage order, then any overlay-only extras.
    ordered = [by_id[s] for s in discovered["stages"] if s in by_id]
    seen = {n["id"] for n in ordered}
    for nid, node in by_id.items():
        if nid not in seen:
            ordered.append(node)
    return {
        "nodes": ordered,
        "edges": edges,
        "source": "discovered",
        "orphans": list(discovered.get("orphans") or []),
    }


def _assert_acyclic(ids: set[str], edges: Sequence[Mapping[str, str]]) -> None:
    adj: dict[str, list[str]] = {i: [] for i in ids}
    for e in edges:
        frm, to = e["from"], e["to"]
        if frm in adj and to in ids:
            adj[frm].append(to)
    state: dict[str, int] = {i: 0 for i in ids}  # 0=unseen 1=stack 2=done
    stack: list[str] = []

    def visit(n: str) -> None:
        if state[n] == 1:
            idx = stack.index(n) if n in stack else 0
            cycle = " -> ".join([*stack[idx:], n])
            raise ValueError(f"pipeline has a cycle: {cycle}")
        if state[n] == 2:
            return
        state[n] = 1
        stack.append(n)
        for nxt in adj[n]:
            visit(nxt)
        stack.pop()
        state[n] = 2

    for n in sorted(ids):
        visit(n)


def _toposort_stages(
    stage_ids: Sequence[str], edges: Sequence[Mapping[str, str]]
) -> list[str]:
    """Return *stage_ids* in deterministic topological order (parents first).

    Ties among ready stages preserve their input order in *stage_ids*.
    """
    import heapq

    pos: dict[str, int] = {}
    unique_ids: list[str] = []
    for sid in stage_ids:
        if sid not in pos:
            pos[sid] = len(unique_ids)
            unique_ids.append(sid)

    adj: dict[str, list[str]] = {sid: [] for sid in unique_ids}
    in_degree: dict[str, int] = {sid: 0 for sid in unique_ids}
    seen_pairs: set[tuple[str, str]] = set()
    for e in edges:
        frm, to = e["from"], e["to"]
        if frm not in pos or to not in pos or frm == to:
            continue
        if (frm, to) in seen_pairs:
            continue
        seen_pairs.add((frm, to))
        adj[frm].append(to)
        in_degree[to] += 1

    heap: list[tuple[int, str]] = [
        (pos[sid], sid) for sid in unique_ids if in_degree[sid] == 0
    ]
    heapq.heapify(heap)
    ordered: list[str] = []
    while heap:
        _, u = heapq.heappop(heap)
        ordered.append(u)
        for v in adj[u]:
            in_degree[v] -= 1
            if in_degree[v] == 0:
                heapq.heappush(heap, (pos[v], v))
    return ordered


def expand_stage_selection(
    manifest: Mapping[str, Any],
    stage_ids: Sequence[str],
    *,
    executable_only: bool = True,
) -> list[dict[str, Any]]:
    """Expand whole-stage ticks to eligible knobs (Phase 1: aggregate)."""
    by_id = {n["id"]: n for n in manifest.get("nodes") or []}
    out: list[dict[str, Any]] = []
    for sid in stage_ids:
        node = by_id.get(str(sid))
        if not node:
            continue
        for knob in node.get("parameters") or []:
            if not knob.get("multiverse_eligible"):
                continue
            if executable_only and knob.get("cost_class") != "aggregate":
                continue
            out.append({"stage": node["id"], **knob})
    return out


def selection_cost_gate(
    selected: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Split selection into executable aggregate vs refused refit/llm.

    ``selected`` entries need ``cost_class`` (and optionally ``key`` /
    ``stage`` / ``paper_axis``).
    """
    ok: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    for item in selected:
        if not isinstance(item, Mapping):
            continue
        cost = str(item.get("cost_class") or "")
        if cost == "aggregate" and item.get("multiverse_eligible", True):
            ok.append(dict(item))
        elif cost in {"refit", "llm"}:
            refused.append(dict(item))
        # display ignored
    return {
        "executable": ok,
        "refused": refused,
        # Executable aggregate ticks may run even if refused ticks are also
        # present; the message warns. Empty executable with refused → not ok.
        "ok": bool(ok),
        "message": (
            ""
            if not refused
            else (
                "Phase 1 refuses refit/llm ticks: "
                + ", ".join(
                    str(r.get("key") or r.get("stage") or r)
                    for r in refused
                )
            )
        ),
    }


def resolve_active_paper_axes(
    *,
    axis_definitions: Any = True,
    axis_weightings: Any = True,
    axis_exclusions: Any = True,
    axis_thresholds: Any = True,
    axis_rounds: Any = True,
    active_axes: Mapping[str, Any] | None = None,
) -> dict[str, bool]:
    """Normalise checkbox / mapping inputs to the five paper axis flags."""

    def _flag(value: Any, default: bool = True) -> bool:
        if value is None or value == "":
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    axes = {
        "definitions": _flag(axis_definitions),
        "weightings": _flag(axis_weightings),
        "exclusions": _flag(axis_exclusions),
        "thresholds": _flag(axis_thresholds),
        "rounds": _flag(axis_rounds),
    }
    if active_axes:
        for key in PAPER_AXES:
            if key in active_axes:
                axes[key] = _flag(active_axes.get(key), axes[key])
    if not any(axes.values()):
        # Avoid empty product; keep canonical single cell via all-off
        # meaning "canonical only" is handled in multiverse runner.
        pass
    return axes


def pipeline_dag_figure(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Build a Plotly-like figure dict for the pipeline DAG."""
    nodes = list(manifest.get("nodes") or [])
    edges = list(manifest.get("edges") or [])
    if not nodes:
        return {"data": [], "layout": {"title": "Empty pipeline"}}

    # Layer by longest path from sources (simple left-to-right layout).
    ids = [n["id"] for n in nodes]
    indeg = {i: 0 for i in ids}
    adj = {i: [] for i in ids}
    for e in edges:
        adj[e["from"]].append(e["to"])
        indeg[e["to"]] = indeg.get(e["to"], 0) + 1
    layer = {i: 0 for i in ids}
    changed = True
    while changed:
        changed = False
        for frm, tos in adj.items():
            for to in tos:
                cand = layer[frm] + 1
                if cand > layer[to]:
                    layer[to] = cand
                    changed = True
    by_layer: dict[int, list[str]] = {}
    for i, L in layer.items():
        by_layer.setdefault(L, []).append(i)
    pos: dict[str, tuple[float, float]] = {}
    for L, members in sorted(by_layer.items()):
        members = sorted(members)
        for j, nid in enumerate(members):
            y = 1.0 - (j + 0.5) / max(len(members), 1)
            pos[nid] = (float(L), y)

    edge_x: list[Any] = []
    edge_y: list[Any] = []
    for e in edges:
        x0, y0 = pos[e["from"]]
        x1, y1 = pos[e["to"]]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]

    node_x = [pos[n["id"]][0] for n in nodes]
    node_y = [pos[n["id"]][1] for n in nodes]
    texts = []
    for n in nodes:
        n_agg = sum(
            1
            for k in n.get("parameters") or []
            if k.get("multiverse_eligible") and k.get("cost_class") == "aggregate"
        )
        texts.append(
            f"{n['title']}<br>aggregate axes: {n_agg}<br>{n.get('permalink')}"
        )

    return {
        "data": [
            {
                "type": "scatter",
                "x": edge_x,
                "y": edge_y,
                "mode": "lines",
                "line": {"width": 1, "color": "#888"},
                "hoverinfo": "none",
                "showlegend": False,
            },
            {
                "type": "scatter",
                "x": node_x,
                "y": node_y,
                "mode": "markers+text",
                "text": [n["id"] for n in nodes],
                "textposition": "top center",
                "marker": {
                    "size": 18,
                    "color": "#2e6da4",
                    "line": {"width": 1, "color": "#1b4f72"},
                },
                "hovertext": texts,
                "hoverinfo": "text",
                "customdata": [n["id"] for n in nodes],
                "showlegend": False,
            },
        ],
        "layout": {
            "title": "Analysis pipeline (CIP-0023)",
            "xaxis": {"visible": False},
            "yaxis": {"visible": False},
            "margin": {"l": 40, "r": 40, "t": 50, "b": 20},
            "height": 420,
            "plot_bgcolor": "rgba(0,0,0,0)",
            "paper_bgcolor": "rgba(0,0,0,0)",
        },
    }


def pipeline_stage_params_md(
    manifest: Mapping[str, Any],
    stage_id: str | None,
    *,
    values: Mapping[str, Any] | None = None,
) -> str:
    """Markdown table of knobs for *stage_id* (cost class + eligibility)."""
    if not stage_id:
        return "_Select a stage to list its multiverse-relevant parameters._"
    node = next(
        (n for n in manifest.get("nodes") or [] if n["id"] == stage_id),
        None,
    )
    if not node:
        return f"_Unknown stage `{stage_id}`._"
    knobs = node.get("parameters") or []
    if not knobs:
        return f"_No declared parameters on `{stage_id}`._"
    values = values or {}
    lines = [
        f"**{node.get('title') or stage_id}** (`{node.get('permalink')}`)",
        "",
        "| Parameter | Cost | Multiverse | Value |",
        "| --- | --- | --- | --- |",
    ]
    for k in knobs:
        key = k["key"]
        val = values.get(key, "—")
        if isinstance(val, (list, dict)):
            val = yaml.safe_dump(val, default_flow_style=True).strip()
        elig = "yes" if k.get("multiverse_eligible") else "no"
        lines.append(
            f"| `{key}` | {k.get('cost_class')} | {elig} | {val} |"
        )
    return "\n".join(lines)


def _store_path_key(block: Any) -> str | None:
    if not isinstance(block, Mapping):
        return None
    filename = block.get("filename")
    if not filename:
        return None
    directory = block.get("directory")
    if directory:
        return f"{str(directory).rstrip('/')}/{filename}"
    return str(filename)


def _iter_role_stores(
    meta: Mapping[str, Any], roles: frozenset[str]
) -> list[tuple[str, str]]:
    """Return ``(role, path_key)`` for store-shaped blocks under *roles*."""
    out: list[tuple[str, str]] = []
    for role in roles:
        if role not in meta:
            continue
        raw = meta.get(role)
        blocks = raw if isinstance(raw, list) else [raw]
        for block in blocks:
            key = _store_path_key(block)
            if key:
                out.append((role, key))
    return out


def _nested_blocks(block: Any):
    """Yield the store blocks under ``specifications`` and ``source``, at any depth."""
    if not isinstance(block, Mapping):
        return
    for name in ("specifications", "source"):
        inner = block.get(name)
        for item in inner if isinstance(inner, list) else [inner]:
            if isinstance(item, Mapping):
                yield item
                yield from _nested_blocks(item)


def _iter_nested_reads(meta: Mapping[str, Any]) -> list[tuple[str, str, bool]]:
    """``(role, path, is_pattern)`` for the stores nested in *meta*'s read blocks.

    A block with a ``filename`` names one file. One with a ``glob`` names every
    file under its ``directory`` that the pattern matches.
    """
    out: list[tuple[str, str, bool]] = []
    for role in sorted(READ_STORE_ROLES):
        raw = meta.get(role)
        for block in raw if isinstance(raw, list) else [raw]:
            for inner in _nested_blocks(block):
                key = _store_path_key(inner)
                if key:
                    out.append((role, key, False))
                elif isinstance(inner.get("glob"), str) and inner["glob"]:
                    path = f"{inner.get('directory') or '.'}/{inner['glob']}"
                    out.append((role, path, True))
    return out


def _path_matches(path: str, pattern: str) -> bool:
    """Whether *pattern* matches all of *path*; ``*`` stays within one folder."""
    import os
    from fnmatch import fnmatchcase

    def match(parts: list[str], wanted: list[str]) -> bool:
        if not wanted:
            return not parts
        if wanted[0] == "**":
            return any(match(parts[i:], wanted[1:]) for i in range(len(parts) + 1))
        return bool(parts) and fnmatchcase(parts[0], wanted[0]) and match(parts[1:], wanted[1:])

    return match(os.path.normpath(path).split("/"), os.path.normpath(pattern).split("/"))


def _pattern_edges(
    patterns: Sequence[tuple[str, str, str]],
    producers: Mapping[str, Sequence[tuple[str, str]]],
    edges: Sequence[Mapping[str, str]],
    stage_ids: Sequence[str],
) -> list[dict[str, str]]:
    """Edges for reads by pattern, given as ``(stage, role, pattern)``.

    A pattern can match files that later stages write, as when an early stage
    lists a whole folder. Such a match is not a dependency, so an edge that
    would close a loop is left out. Stages that come earlier in *stage_ids* are
    joined first, so that two stages listing the same folder keep their order.
    """
    following: dict[str, set[str]] = {}
    for e in edges:
        following.setdefault(e["from"], set()).add(e["to"])

    def reaches(start: str, end: str) -> bool:
        seen, todo = {start}, [start]
        while todo:
            for sid in following.get(todo.pop(), ()):
                if sid not in seen:
                    seen.add(sid)
                    todo.append(sid)
        return end in seen

    position = {sid: i for i, sid in enumerate(stage_ids)}
    matches = [
        {"from": pid, "to": cid, "via": store, "write_role": write_role, "read_role": read_role}
        for cid, read_role, pattern in patterns
        for store in sorted(producers)
        if _path_matches(store, pattern)
        for pid, write_role in producers[store]
    ]
    matches.sort(key=lambda e: position[e["from"]] > position[e["to"]])
    out: list[dict[str, str]] = []
    for edge in matches:
        if edge not in out and not reaches(edge["to"], edge["from"]):
            following.setdefault(edge["from"], set()).add(edge["to"])
            out.append(edge)
    return out


def _iter_inherit_specs(meta: Mapping[str, Any]):
    """Yield ``inherit`` mapping entries declared on *meta*."""
    raw = meta.get("inherit")
    if isinstance(raw, Mapping):
        yield raw
    elif isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, Mapping):
                yield item


def _resolve_inherit_parent_id(
    stage: Mapping[str, Any],
    inh_spec: Mapping[str, Any],
    *,
    stage_id_set: set[str],
    path_to_id: Mapping[Path, str],
    root_path: Path | None,
) -> str | None:
    """Resolve an ``inherit`` mapping on *stage* to a stage id in *stage_id_set*."""
    import os

    raw_dir = os.path.expandvars(str(inh_spec.get("directory") or ".")).strip()
    raw_file = inh_spec.get("filename")
    file_str = (
        os.path.expandvars(str(raw_file)).strip()
        if raw_file is not None and str(raw_file).strip()
        else None
    )

    stage_path = stage.get("path")
    base_dir: Path | None = None
    if stage_path:
        base_dir = Path(str(stage_path)).parent
    elif root_path is not None:
        base_dir = root_path

    if base_dir is not None:
        try:
            inh_dir = (base_dir / (raw_dir or ".")).resolve()
            if file_str:
                cand = (inh_dir / file_str).resolve()
                if cand in path_to_id:
                    return path_to_id[cand]
                if cand.with_suffix(".md") in path_to_id:
                    return path_to_id[cand.with_suffix(".md")]
            elif inh_dir in path_to_id:
                return path_to_id[inh_dir]
        except OSError:
            pass

    if file_str and Path(file_str).name not in ("_referia.yml", "_referia.md"):
        stem = Path(file_str).stem
        if raw_dir in ("", ".", "./") and stem in stage_id_set:
            return stem
        rel_id = (Path(raw_dir) / stem).as_posix().lstrip("./")
        if rel_id in stage_id_set:
            return rel_id
        if stem in stage_id_set:
            return stem
    elif raw_dir not in ("", ".", "./"):
        norm_rel = Path(raw_dir).as_posix().lstrip("./")
        if norm_rel in stage_id_set:
            return norm_rel
        dir_name = Path(raw_dir).name
        if dir_name in stage_id_set:
            return dir_name

    return None


def discover_pipeline_edges(
    root: str | Path | None = None,
    *,
    stages: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Infer stage ordering and edges from declared stores and ``inherit`` links.

    *stages* is a sequence of mappings with ``id``, ``meta`` (frontmatter
    dict), and optional ``path``. When *stages* is omitted, load referia
    markdown under *root* (``layout: referia``) via ``python-frontmatter``
    when available.

    Returns ``{"stages": [...], "edges": [...], "orphans": [...], "producers": {...}}``
    where ``stages`` is topologically sorted (parents before children),
    edges are ``{"from", "to", "via", "write_role", "read_role"}`` (with
    ``via == "inherit"`` for inheritance links), and ``orphans`` are reads
    with no declared writer (external seeds). Raises ``ValueError`` on cycles.

    Stores listed under ``specifications`` or ``source`` count as reads. One
    given by a ``glob`` is joined to each stage whose output it matches.
    """
    from collections import defaultdict

    root_path = Path(root).resolve() if root is not None else None
    if stages is None:
        if root_path is None:
            raise ValueError("root or stages is required")
        stages = _load_referia_stage_metas(root_path)

    producers: dict[str, list[tuple[str, str]]] = defaultdict(list)
    consumers: dict[str, list[tuple[str, str]]] = defaultdict(list)
    stage_ids: list[str] = []
    valid_stages: list[tuple[str, Mapping[str, Any], Mapping[str, Any]]] = []
    path_to_id: dict[Path, str] = {}
    patterns: list[tuple[str, str, str]] = []
    for stage in stages:
        sid = str(stage.get("id") or "")
        meta = stage.get("meta") or {}
        if not sid or not isinstance(meta, Mapping):
            continue
        stage_ids.append(sid)
        valid_stages.append((sid, stage, meta))
        raw_path = stage.get("path")
        if raw_path:
            try:
                resolved = Path(str(raw_path)).resolve()
                path_to_id[resolved] = sid
                if resolved.name in ("_referia.yml", "_referia.md"):
                    path_to_id.setdefault(resolved.parent, sid)
            except OSError:
                pass
        for role, key in _iter_role_stores(meta, WRITE_STORE_ROLES):
            producers[key].append((sid, role))
        for role, key in _iter_role_stores(meta, READ_STORE_ROLES):
            consumers[key].append((sid, role))
        for role, path, is_pattern in _iter_nested_reads(meta):
            if is_pattern:
                patterns.append((sid, role, path))
            elif (sid, role) not in consumers[path]:
                consumers[path].append((sid, role))

    stage_id_set = set(stage_ids)
    edges: list[dict[str, str]] = []
    orphans: list[dict[str, str]] = []
    for store, cons in sorted(consumers.items()):
        prods = producers.get(store, [])
        for cid, read_role in cons:
            if not prods:
                orphans.append(
                    {"to": cid, "via": store, "read_role": read_role}
                )
                continue
            for pid, write_role in prods:
                if pid == cid:
                    continue
                edges.append(
                    {
                        "from": pid,
                        "to": cid,
                        "via": store,
                        "write_role": write_role,
                        "read_role": read_role,
                    }
                )

    seen_inherit: set[tuple[str, str]] = set()
    for sid, stage, meta in valid_stages:
        for inh_spec in _iter_inherit_specs(meta):
            parent_id = _resolve_inherit_parent_id(
                stage,
                inh_spec,
                stage_id_set=stage_id_set,
                path_to_id=path_to_id,
                root_path=root_path,
            )
            if parent_id is None or parent_id not in stage_id_set:
                continue
            if (parent_id, sid) in seen_inherit:
                continue
            seen_inherit.add((parent_id, sid))
            edges.append(
                {
                    "from": parent_id,
                    "to": sid,
                    "via": "inherit",
                    "write_role": "inherit",
                    "read_role": "inherit",
                }
            )

    edges += _pattern_edges(patterns, producers, edges, stage_ids)
    _assert_acyclic(stage_id_set, edges)
    ordered_stages = _toposort_stages(stage_ids, edges)
    return {
        "stages": ordered_stages,
        "edges": edges,
        "orphans": orphans,
        "producers": {k: [p for p, _ in v] for k, v in producers.items()},
    }


def _load_referia_stage_metas(root: Path) -> list[dict[str, Any]]:
    try:
        import frontmatter
    except ImportError as exc:
        raise ImportError(
            "discover_pipeline_edges from a study root requires "
            "python-frontmatter"
        ) from exc

    out: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.md")):
        try:
            post = frontmatter.load(path)
        except Exception:
            continue
        meta = dict(post)
        if meta.get("layout") != "referia":
            continue
        if path.stem in {"index", "README"}:
            continue
        out.append({"id": path.stem, "meta": meta, "path": str(path)})
    return out
