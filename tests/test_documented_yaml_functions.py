"""YAML examples in the docs name only functions that YAML can call (CIP-0028)."""

import re
from pathlib import Path

import pytest

from referia.assess.compute import Compute

ROOT = Path(__file__).resolve().parents[1]
FUNCTION = re.compile(r"^[\s#-]*function:\s*([A-Za-z_]\w*)", re.MULTILINE)
DOCUMENTS = sorted(
    path
    for path in [
        *ROOT.glob("docs/*.md"),
        *ROOT.glob("examples/**/*.md"),
        *ROOT.glob("examples/**/*.yml"),
        ROOT / "README.md",
        ROOT / "referia/assess/compute/__init__.py",
    ]
    if FUNCTION.search(path.read_text(encoding="utf-8"))
)


@pytest.fixture(scope="module")
def callable_names():
    return {entry["name"] for entry in Compute({"input": {}})._compute_functions_list()}


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT)))
def test_yaml_examples_name_callable_functions(path, callable_names):
    named = set(FUNCTION.findall(path.read_text(encoding="utf-8")))
    assert named <= callable_names, f"YAML cannot call {sorted(named - callable_names)}"


def test_guides_are_checked():
    names = {path.name for path in DOCUMENTS}
    assert {"llm_pdf_review.md", "llm_integration.md", "YOUR_CONFIG_MIGRATION.md"} <= names
