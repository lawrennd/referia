#!/usr/bin/env python3
"""Check that code moved between modules is unchanged (CIP-0040).

Compares two git revisions. Functions are matched by name across every changed
Python file, because a move changes the file. Reports:

- a function or module-level name whose code changed, or that has disappeared
- one that is now defined more times than before (copied, not moved)
- a comment that is missing

Usage::

    python scripts/check_moved_code.py origin/main HEAD

Exits with 1 when it finds a problem. Test files are left out, since a move
updates their imports and patch targets.
"""

from __future__ import annotations

import argparse
import ast
import io
import subprocess
import sys
import tokenize
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import PurePosixPath


@dataclass
class Definition:
    """One function, or one name assigned at module level."""

    name: str
    path: str
    line: int
    code: str
    comments: list[str] = field(default_factory=list)


@dataclass
class Snapshot:
    """The definitions and the other comments of a set of files."""

    definitions: dict[str, list[Definition]]
    loose_comments: list[tuple[str, str, int]]


def _start_line(node: ast.stmt) -> int:
    decorators = getattr(node, "decorator_list", [])
    return min([node.lineno, *(d.lineno for d in decorators)])


def _collect(tree: ast.Module) -> list[tuple[str, ast.stmt]]:
    """Name every method and every module-level function and assignment."""
    found: list[tuple[str, ast.stmt]] = []

    def visit(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append((prefix + node.name, node))
            elif isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, ast.Assign):
                names = [ast.unparse(target) for target in node.targets]
                found.append((prefix + ", ".join(names), node))
            elif isinstance(node, ast.AnnAssign):
                found.append((prefix + ast.unparse(node.target), node))

    visit(tree.body, "")
    return found


def _comments(source: str) -> list[tuple[int, str]]:
    """Return ``(line, text)`` for each comment that has words in it."""
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [
        (token.start[0], token.string)
        for token in tokens
        if token.type == tokenize.COMMENT and any(c.isalnum() for c in token.string)
    ]


def snapshot(files: dict[str, str]) -> Snapshot:
    """Read the definitions and comments of *files* (path to source)."""
    definitions: dict[str, list[Definition]] = defaultdict(list)
    loose: list[tuple[str, str, int]] = []
    for path, source in files.items():
        owner: dict[int, Definition] = {}
        for name, node in _collect(ast.parse(source, filename=path)):
            definition = Definition(name, path, node.lineno, ast.dump(node))
            definitions[name].append(definition)
            for line in range(_start_line(node), (node.end_lineno or node.lineno) + 1):
                owner[line] = definition
        for line, text in _comments(source):
            if line in owner:
                owner[line].comments.append(text)
            else:
                loose.append((text, path, line))
    return Snapshot(dict(definitions), loose)


def _bare(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def compare(before: Snapshot, after: Snapshot) -> list[str]:
    """Describe everything in *before* that *after* changed or lost."""
    problems: list[str] = []
    by_bare_name: dict[str, list[Definition]] = defaultdict(list)
    for name, found in after.definitions.items():
        by_bare_name[_bare(name)].extend(found)

    for name, old_list in before.definitions.items():
        # A method moved to another class keeps only its last name.
        new_list = after.definitions.get(name) or by_bare_name.get(_bare(name), [])
        if name in after.definitions and len(new_list) > len(old_list):
            # ``log`` is made in every module, so it is expected to be repeated.
            if name != "log":
                places = ", ".join(f"{d.path}:{d.line}" for d in new_list)
                problems.append(f"defined more than once: {name} ({places})")
        remaining = list(new_list)
        unmatched = []
        for old in old_list:
            same = next((new for new in remaining if new.code == old.code), None)
            if same is None:
                unmatched.append((old, None))
            else:
                remaining.remove(same)
                unmatched.append((old, same))
        for old, new in unmatched:
            where = f"{old.path}:{old.line}"
            if new is None and not remaining:
                problems.append(f"disappeared: {name} ({where})")
                continue
            if new is None:
                new = remaining.pop(0)
                problems.append(f"changed: {name} ({where} -> {new.path}:{new.line})")
            lost = Counter(old.comments) - Counter(new.comments)
            problems.extend(
                f"comment missing from {name} ({where}): {text}"
                for text in lost.elements()
            )

    left = Counter(text for text, _, _ in after.loose_comments)
    for text, path, line in before.loose_comments:
        if left[text]:
            left[text] -= 1
        else:
            problems.append(f"comment missing ({path}:{line}): {text}")
    return problems


def _git(repo: str, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True, check=True
    )
    return done.stdout


def _is_test(path: str) -> bool:
    parts = PurePosixPath(path)
    return "tests" in parts.parts or parts.name in ("conftest.py",)


def read_revision(repo: str, revision: str, paths: list[str]) -> dict[str, str]:
    """Return the source of each of *paths* that exists at *revision*."""
    if not paths:
        return {}
    present = _git(repo, "ls-tree", "-r", "--name-only", revision, "--", *paths)
    return {p: _git(repo, "show", f"{revision}:{p}") for p in present.splitlines()}


def check(repo: str, base: str, head: str) -> list[str]:
    """Compare the Python files that differ between two revisions of *repo*."""
    changed = _git(repo, "diff", "--name-only", "--no-renames", base, head)
    paths = [p for p in changed.splitlines() if p.endswith(".py") and not _is_test(p)]
    return compare(
        snapshot(read_revision(repo, base, paths)),
        snapshot(read_revision(repo, head, paths)),
    )


def main(argv: list[str] | None = None) -> int:
    """Run the check and print what it finds."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("base", help="revision before the move")
    parser.add_argument("head", nargs="?", default="HEAD", help="revision after it")
    parser.add_argument("--repo", default=".", help="path of the git repository")
    args = parser.parse_args(argv)
    problems = check(args.repo, args.base, args.head)
    for problem in problems:
        print(problem)
    print(f"{len(problems)} problem(s) found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
