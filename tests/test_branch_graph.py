"""The graph of a study's branches: what divides, and what is drawn once (CIP-0023, CIP-0045)."""

from __future__ import annotations

from referia.assess.branch_graph import branch_graph

STAGES = ["chunk", "extract", "embed", "cluster", "arms"]


def _state(variants: dict, *, primary_only=("gather",)) -> dict:
    """*variants* gives, for each branch, its own stages' states and where others come from.

    A stage is ``"primary"`` or a branch's name when its result is taken from
    there, and a state otherwise.
    """
    sources = {"primary", *variants}
    everything = [*STAGES, *primary_only]

    def cell(value):
        if value == "primary":
            return {"state": "shared", "source": value}
        if value in sources:
            return {"state": "reused", "source": value}
        return {"state": value, "source": None}

    branches = [{
        "name": "primary", "primary": True, "set": {},
        "cells": {sid: cell("saved") for sid in everything},
    }]
    for name, (values, settings) in variants.items():
        cells = {sid: cell(v) for sid, v in zip(STAGES, values)}
        cells.update({sid: cell("not_applicable") for sid in primary_only})
        branches.append({"name": name, "primary": False, "set": settings, "cells": cells})
    return {
        "stages": [{"id": s, "primary_only": s in primary_only} for s in everything],
        "branches": branches,
    }


P, OK, OLD = "primary", "current", "out_of_date"
GRID = {
    "k60": ([P, P, P, OK, OK], {"cluster": {"n_vq": 60}}),
    "b": ([P, OK, OK, OK, OLD], {"extract": {"prompt": "B"}}),
    "b_k60": ([P, "b", "b", OLD, OLD], {"extract": {"prompt": "B"}, "cluster": {"n_vq": 60}}),
}


def _by(graph, branch):
    return [n for n in graph["nodes"] if n["branch"] == branch]


def _lines(graph):
    names = {n["id"]: (n["branch"] or "+".join(n["branches"]), n["column"]) for n in graph["nodes"]}
    return {(names[e["from"]], names[e["to"]]) for e in graph["edges"]}


def test_columns_run_between_the_stages_where_branches_divide():
    graph = branch_graph(_state(GRID))
    assert graph["columns"] == [["chunk"], ["extract", "embed"], ["cluster", "arms"], ["gather"]]


def test_shared_and_reused_results_are_drawn_once():
    graph = branch_graph(_state(GRID))
    assert [n["column"] for n in _by(graph, "primary")] == [0, 1, 2, 3]
    assert [n["column"] for n in _by(graph, "k60")] == [2]
    assert [n["column"] for n in _by(graph, "b")] == [1, 2]
    assert [n["column"] for n in _by(graph, "b_k60")] == [2]


def test_each_branch_leaves_from_the_last_results_it_shares():
    assert _lines(branch_graph(_state(GRID))) == {
        (("primary", 0), ("primary", 1)), (("primary", 1), ("primary", 2)),
        (("primary", 2), ("primary", 3)), (("primary", 1), ("k60", 2)),
        (("primary", 0), ("b", 1)), (("b", 1), ("b", 2)), (("b", 1), ("b_k60", 2)),
    }


def test_branches_that_leave_later_are_nearer_the_one_they_leave():
    graph = branch_graph(_state({"b": GRID["b"], "b_k60": GRID["b_k60"], "k60": GRID["k60"]}))
    rows = {n["branch"]: n["row"] for n in graph["nodes"]}
    assert rows == {"primary": 0, "k60": 1, "b": 2, "b_k60": 3}
    assert graph["n_rows"] == 4


def test_a_node_shows_the_state_that_most_needs_attention():
    node = _by(branch_graph(_state(GRID)), "b")[1]
    assert (node["state"], node["count"], node["total"]) == (OLD, 1, 2)
    assert node["stages"] == [{"id": "cluster", "state": OK}, {"id": "arms", "state": OLD}]


def test_settings_are_on_the_node_whose_stages_they_change():
    graph = branch_graph(_state(GRID))
    assert _by(graph, "b_k60")[0]["settings"] == {"n_vq": 60}
    assert [n["settings"] for n in _by(graph, "b")] == [{"prompt": "B"}, {}]


def test_a_stage_without_results_is_not_drawn():
    graph = branch_graph(_state({"x": (["not_applicable", OK, P, OK, OK], {})}))
    nodes = _by(graph, "x")
    assert [s["id"] for n in nodes for s in n["stages"]] == ["extract", "cluster", "arms"]
    assert (("primary", 0), ("x", 1)) not in _lines(graph)  # nothing before it is shared


def test_a_source_that_is_missing_or_goes_round_in_a_circle_is_left_out():
    state = _state({"x": ([P, "y", OK, OK, OK], {}), "y": ([P, "x", OK, OK, OK], {})})
    state["branches"][1]["cells"]["embed"]["source"] = "gone"
    graph = branch_graph(state)
    assert [s["id"] for n in _by(graph, "x") for s in n["stages"]] == ["cluster", "arms"]


def test_a_study_without_variants_is_one_line():
    graph = branch_graph(_state({}))
    assert graph["columns"] == [STAGES, ["gather"]]
    assert len(graph["nodes"]) == 2 and len(graph["edges"]) == 1


def test_many_branches_are_folded_into_counts():
    many = {f"k{i}": ([P, P, P, OLD if i < 3 else OK, OK], {}) for i in range(12)}
    graph = branch_graph(_state({**many, "b": GRID["b"], "b_k60": GRID["b_k60"]}), max_branches=10)
    folded = [n for n in graph["nodes"] if n["branches"]]
    assert len(folded) == 1
    assert folded[0]["branches"] == list(many)
    assert folded[0]["counts"] == {OLD: 3, OK: 9}
    assert folded[0]["state"] == OLD
    assert _by(graph, "b_k60")  # one branch on its own is not folded
    assert len({n["row"] for n in graph["nodes"]}) == graph["n_rows"] == 4
    assert (("primary", 1), ("+".join(many), 2)) in _lines(graph)
