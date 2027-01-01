"""Modules split out of the routes and the reviewer stand on their own (CIP-0040)."""

import ast
import importlib
import subprocess
import sys
from pathlib import Path

import pytest

import referia

_PACKAGE = Path(referia.__file__).parent

#: Each new module, and the module that its code came from.
MOVED = {
    "referia.web.responses": "referia.web.routes",
    "referia.web.reviewers": "referia.web.routes",
    "referia.web.directory": "referia.web.routes",
    "referia.web.populate": "referia.web.routes",
    "referia.assess.record_documents": "referia.assess.web_review",
}


def _source(module):
    return _PACKAGE.joinpath(*module.split(".")[1:]).with_suffix(".py").read_text()


def _names_defined(module):
    """Functions and constants that *module* defines itself."""
    for node in ast.parse(_source(module)).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            yield node.targets[0].id


@pytest.fixture(scope="module")
def fresh_imports():
    """Import each module first in its own process, all at the same time."""
    started = {
        module: subprocess.Popen(
            [sys.executable, "-c", f"import {module}"],
            cwd=_PACKAGE.parent,
            stderr=subprocess.PIPE,
            text=True,
        )
        for module in MOVED
    }
    return {module: (p.communicate()[1], p.returncode) for module, p in started.items()}


@pytest.mark.parametrize("module", MOVED)
def test_imports_on_its_own(module, fresh_imports):
    errors, code = fresh_imports[module]
    assert code == 0, errors


@pytest.mark.parametrize("module, origin", MOVED.items())
def test_does_not_import_the_module_it_came_from(module, origin):
    parent, _, name = origin.rpartition(".")
    for node in ast.walk(ast.parse(_source(module))):
        if isinstance(node, ast.Import):
            assert origin not in [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "use absolute imports, which this test can read"
            assert node.module != origin
            assert not (node.module == parent and name in [a.name for a in node.names])


@pytest.mark.page_run_records  # its fixture replaces one of the names compared
@pytest.mark.parametrize("module, origin", MOVED.items())
def test_old_imports_give_the_same_objects(module, origin):
    new, old = importlib.import_module(module), importlib.import_module(origin)
    names = [name for name in _names_defined(module) if name != "log"]
    if module == "referia.assess.record_documents":
        # The rest were methods, and have new names and arguments.
        names = ["DOCUMENT_KINDS", "LOCAL_FILE_KINDS", "_pdf_page_count"]
    assert names
    for name in names:
        assert getattr(old, name) is getattr(new, name), name
