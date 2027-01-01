"""The study's own code behind the functions a stage names.

A study can keep compute functions of its own, called candidates (CIP-002A), which
often import helpers from elsewhere in the study. This module finds the files
that each one depends on, so that a run can record them and a variant's freshness
can take them into account. ``vongole`` follows the imports.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from referia.config.candidates import resolve_candidate_paths

# {candidate: {path from the study root: SHA-256}}
StudyCode = dict[str, dict[str, str]]


def named_functions(interface: Any) -> list[str]:
    """Every compute function that a stage's configuration names.

    That is each ``function``, and the names in each ``function_args``, wherever
    they are in the configuration, with what it inherits.
    """
    names: dict[str, None] = {}

    def collect(node: Any) -> None:
        if isinstance(node, Mapping):
            function_args = node.get("function_args")
            given = [node.get("function")]
            if isinstance(function_args, Mapping):
                given += function_args.values()
            names.update((n.strip(), None) for n in given if isinstance(n, str) and n.strip())
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for item in node:
                collect(item)

    for key in list(interface.keys()):
        if key != "inherit" and key in interface:
            collect(interface[key])
    return list(names)


def declared_candidates(root: Path, read: Callable[[Path], Any]) -> dict[str, Path]:
    """The file that declares each candidate in the study's ``_compute`` folder.

    Nothing is imported. A name that is not written out in the decorator is missed.
    """
    from vongole.candidates import candidate_files

    paths = resolve_candidate_paths("development", None, root)
    try:
        files = candidate_files(paths or [], project_root=root)
    except ValueError:  # a link that leads out of the study, which no run accepts
        return {}
    return {name: path for path in files for name in read(path).candidates}


def loaded_code(root: str | Path, names: Iterable[str]) -> StudyCode:
    """The files behind those of *names* that are candidates loaded from *root*.

    A process keeps the helpers it has imported when their files change. The
    digests are of the versions it loaded, which are those that it runs.
    """
    from vongole.candidates import get_candidates, loaded_study_sources
    from vongole.evidence.study import study_sources

    root = Path(root).resolve()
    candidates = get_candidates()
    out: StudyCode = {}
    loaded: dict[str, str] | None = None
    for name in names:
        if name not in candidates:
            continue
        source = inspect.getsourcefile(inspect.unwrap(candidates[name].callable))
        path = Path(source or "").resolve()
        if not path.is_relative_to(root) or not path.is_file():
            continue
        if loaded is None:
            loaded = loaded_study_sources(root)
        files = study_sources(path, root)
        out[name] = {file: loaded.get(file, sha256) for file, sha256 in files.items()}
    return out


def code_in_use(reviewer: Any) -> StudyCode:
    """The study code behind an open stage, with any candidates called indirectly.

    An admitted function can call a candidate that the stage does not name.
    """
    from vongole.candidates import loaded_study_sources

    noted = getattr(reviewer, "_study_code", None)
    if not isinstance(noted, dict):
        return {}
    used = getattr(reviewer, "candidates_used", list)()
    if used:
        # A helper imported while a function runs is noted before it can change.
        loaded_study_sources(reviewer._operator_project_root)
    others = [name for name in used if name not in noted]
    return {**loaded_code(reviewer._operator_project_root, others), **noted}


def all_files(code: StudyCode) -> dict[str, str]:
    """The files of every candidate in *code* together."""
    return dict(sorted((f, sha) for files in code.values() for f, sha in files.items()))


def code_record(code: StudyCode) -> dict[str, Any]:
    """*code* as ``run.yml`` holds it: a digest for each candidate, and the files."""
    from vongole.evidence.digest import combined_digest

    return {
        "candidates": {name: combined_digest(code[name]) for name in sorted(code)},
        "files": all_files(code),
    }
