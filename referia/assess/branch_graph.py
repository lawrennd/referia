"""Where the branches of a study divide, and which results they share (CIP-0023, CIP-0045).

:func:`branch_graph` turns the state from
:func:`~referia.assess.pipeline_state.pipeline_state` into nodes and edges. It
reads no files, so the graph cannot disagree with the grid.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

__all__ = ["MAX_BRANCHES", "branch_graph"]

# With more branches than this, those at the end of a split are drawn as counts.
MAX_BRANCHES = 40

# A node for several stages shows the state that most needs attention.
_MOST_URGENT = (
    "running", "failed", "stopped", "out_of_date", "upstream_out_of_date",
    "not_run", "queued", "saved", "reused", "shared", "current",
)


def branch_graph(state: Mapping[str, Any], *, max_branches: int = MAX_BRANCHES) -> dict[str, Any]:
    """Columns, rows, nodes and edges of the graph of a study's branches.

    Each branch has a row that holds only the results it made itself, so a
    result used by several branches is drawn once. Columns are runs of stages
    between two splits; ``primary_only`` stages have a column of their own at
    the end. An edge leads to a branch from the last results that it shares.

    A node has ``branch``, ``row``, ``column``, its ``stages`` (each ``id`` and
    ``state``), the most urgent ``state`` with the ``count`` of stages in it,
    and the ``settings`` made in those stages. A node that stands for several
    branches has ``branches`` instead of ``stages``.
    """
    order = [s["id"] for s in state["stages"] if not s["primary_only"]]
    last = [s["id"] for s in state["stages"] if s["primary_only"]]
    branches = {b["name"]: b for b in state["branches"]}
    owners = {
        name: [_owner(branches, name, sid) for sid in order] for name in branches
    }
    splits = {
        name: row.index(name) for name, row in owners.items() if name in row
    }
    starts = sorted({0, *splits.values()}) if order else []
    columns = [order[a:b] for a, b in zip(starts, [*starts[1:], len(order)])]
    column_of = [sum(i >= a for a in starts) - 1 for i in range(len(order))]

    parents: dict[str, tuple[str, int] | None] = {}
    for name, first in splits.items():
        before = [i for i in range(first) if owners[name][i] in splits]
        owner = owners[name][before[-1]] if before else None
        parents[name] = (owner, column_of[before[-1]]) if owner else None
    rows = _row_order(parents, splits)

    folded = _folded(parents, rows) if len(branches) > max_branches else {}
    hidden = {name for group in folded.values() for name in group}
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    ids: dict[tuple[str, int], str] = {}
    row = 0
    for name in rows:
        if name in hidden:
            continue
        mine: list[str] = []
        for c, stages in enumerate([*columns, last] if branches[name]["primary"] else columns):
            own = [
                sid for sid in stages
                if c == len(columns) or owners[name][order.index(sid)] == name
            ]
            if not own:
                continue
            node = _node(branches[name], row, c, own, len(nodes))
            nodes.append(node)
            ids[name, c] = node["id"]
            mine.append(node["id"])
        edges += [{"from": a, "to": b} for a, b in zip(mine, mine[1:])]
        parent = parents[name]
        if parent is not None and parent in ids and mine:
            edges.append({"from": ids[parent], "to": mine[0]})
        row += 1
        for (owner, column), group in folded.items():
            if owner != name:
                continue
            counts = Counter(_worst(_own_states(branches[n])) for n in group)
            node = {
                "id": f"node-{len(nodes)}", "branch": None, "row": row,
                "column": column_of[splits[group[0]]], "stages": [], "settings": {},
                "branches": list(group), "state": _worst(list(counts.elements())),
                "counts": {s: counts[s] for s in _MOST_URGENT if counts[s]},
                "count": len(group), "total": len(group),
            }
            nodes.append(node)
            edges.append({"from": ids[owner, column], "to": node["id"]})
            row += 1
    if last and any(n["column"] == len(columns) for n in nodes):
        columns.append(last)
    return {"columns": columns, "n_rows": row, "nodes": nodes, "edges": edges}


def _owner(branches: Mapping[str, Mapping[str, Any]], name: str, sid: str) -> str | None:
    """The branch whose own result of stage *sid* the branch *name* uses, if there is one."""
    seen = set()
    while name in branches and name not in seen:
        seen.add(name)
        cell = branches[name]["cells"][sid]
        if cell["state"] == "not_applicable":
            return None
        if not cell["source"]:
            return name
        name = cell["source"]
    return None


def _row_order(
    parents: Mapping[str, tuple[str, int] | None], splits: Mapping[str, int]
) -> list[str]:
    """Each branch below the one it divides from; the latest splits come first.

    That order keeps lines from crossing: one that leaves early passes on the
    left of those that leave later.
    """
    children: dict[str | None, list[str]] = {}
    for name, parent in parents.items():
        children.setdefault(parent[0] if parent else None, []).append(name)
    out: list[str] = []
    waiting = list(reversed(children.get(None, [])))
    while waiting:
        name = waiting.pop()
        out.append(name)
        below = sorted(children.get(name, []), key=lambda n: -splits[n])
        waiting += reversed(below)
    return out


def _folded(
    parents: Mapping[str, tuple[str, int] | None], rows: Sequence[str]
) -> dict[tuple[str, int], list[str]]:
    """Branches that nothing divides from, by where they divide, if there are several."""
    used = {parent[0] for parent in parents.values() if parent}
    groups: dict[tuple[str, int], list[str]] = {}
    for name in rows:
        parent = parents[name]
        if parent is not None and name not in used:
            groups.setdefault(parent, []).append(name)
    return {parent: group for parent, group in groups.items() if len(group) > 1}


def _own_states(branch: Mapping[str, Any]) -> list[str]:
    return [
        c["state"] for c in branch["cells"].values()
        if c["state"] != "not_applicable" and not c["source"]
    ]


def _worst(states: Sequence[str]) -> str:
    return min(states, key=_MOST_URGENT.index)


def _node(
    branch: Mapping[str, Any], row: int, column: int, stages: Sequence[str], number: int
) -> dict[str, Any]:
    held = [{"id": sid, "state": branch["cells"][sid]["state"]} for sid in stages]
    states = [s["state"] for s in held if s["state"] != "not_applicable"] or ["saved"]
    worst = _worst(states)
    return {
        "id": f"node-{number}", "branch": branch["name"], "row": row, "column": column,
        "stages": held, "branches": [], "counts": {}, "state": worst,
        "count": states.count(worst), "total": len(states),
        "settings": {
            key: value for sid in stages for key, value in (branch["set"].get(sid) or {}).items()
        },
    }
