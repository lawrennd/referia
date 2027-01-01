"""The configurations and functions in the guides and examples work."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referia.config.compute_rules import compute_warnings, profile_effects
from referia.web.app import create_app

ROOT = Path(__file__).resolve().parent.parent
# Out of date, and listed in the task 2027-01-01_guides-describe-what-does-not-work.
NOT_YET_CORRECTED = {
    "assessment.rst",
    "thesis_llm_review_example.yml",
    "YOUR_CONFIG_MIGRATION.md",
}
GUIDES = sorted(
    path
    for pattern in ("README.md", "docs/**/*.rst", "docs/**/*.md", "examples/**/*.yml", "examples/**/*.md")
    for path in ROOT.glob(pattern)
    if "_build" not in path.parts and path.name not in NOT_YET_CORRECTED and "cips" not in path.parts
)


def _blocks(path: Path, language: str) -> list[str]:
    """The code blocks in *language* of a Markdown or reStructuredText guide."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".md":
        return re.findall(rf"^```{language}\n(.*?)^```", text, re.S | re.M)
    found = re.findall(rf"^\.\. code-block:: {language}\n\n((?:    .*\n|\n)+)", text, re.M)
    return [re.sub(r"^    ", "", block, flags=re.M) for block in found]


def _config(path: Path) -> str:
    (block,) = [b for b in _blocks(path, "yaml") if "referia_config_version" in b and "title:" in b]
    return block


@pytest.fixture
def candidates(monkeypatch):
    from vongole.candidates import clear_candidates

    def forget():
        clear_candidates()
        for name in [n for n in sys.modules if n.split(".")[0] == "_compute"]:
            del sys.modules[name]

    monkeypatch.setattr(sys, "path", list(sys.path))
    forget()
    yield
    forget()


@pytest.mark.parametrize("path", GUIDES, ids=lambda p: str(p.relative_to(ROOT)))
def test_named_functions_can_be_called(path):
    text = path.read_text(encoding="utf-8")
    own = set(re.findall(r'@candidate\("(\w+)"', text))
    # Only keys in YAML: an indented `function:` or `- function:`.
    named = set(re.findall(r"^\s+(?:- )?function: *['\"]?(\w+)['\"]?\s*(?:#.*)?$", text, re.M))
    assert named <= set(profile_effects()) | own


def test_the_quick_start_can_be_served_and_read(tmp_path, monkeypatch):
    guide = ROOT / "docs/quickstart.rst"
    (tmp_path / "submissions.csv").write_text(_blocks(guide, "text")[0].strip() + "\n")
    (tmp_path / "_referia.yml").write_text(_config(guide))
    app = create_app("_referia.yml", str(tmp_path))
    with TestClient(app) as client:
        page = client.get("/").text
        assert "Learning from little data" in page and "13 words" in page
        assert list(compute_warnings(app.state.reviewer._interface)) == []
        app.state.reviewer.set_value("Score", 4)
        assert client.post("/save", data={"index": "smith"}).status_code == 200
    monkeypatch.chdir(tmp_path)
    shown: list = []
    exec(_blocks(guide, "python")[0], {"print": shown.append})
    assert shown == [4]


def test_the_readme_notebook_example_starts(tmp_path, monkeypatch):
    guide = ROOT / "docs/quickstart.rst"
    (tmp_path / "submissions.csv").write_text(_blocks(guide, "text")[0].strip() + "\n")
    (tmp_path / "_referia.yml").write_text(_config(guide))
    monkeypatch.chdir(tmp_path)
    (example,) = [b for b in _blocks(ROOT / "README.md", "python") if "Scorer" in b]
    exec(example, {})


def test_the_pdf_guide_drafts_a_comment(tmp_path, monkeypatch, candidates):
    from referia.util import text
    from vongole.functions import llm

    guide = ROOT / "docs/llm_pdf_review.md"
    (tmp_path / "_compute").mkdir()
    (tmp_path / "_compute/__init__.py").write_text(_blocks(guide, "python")[0])
    (tmp_path / "theses.csv").write_text("Name,File\nsmith,smith.pdf\n")
    (tmp_path / "_referia.yml").write_text(_config(guide))
    monkeypatch.setattr(text, "pdf_extract_text", lambda name, directory, max_chars: f"text of {directory}/{name}")
    monkeypatch.setattr(text, "pdf_extract_comments", lambda name, directory, comment_types: f"marks in {name}")
    sent: list = []
    monkeypatch.setattr(llm, "_default_complete", lambda prompt, **kw: sent.append((prompt, kw)) or "A draft")
    app = create_app("_referia.yml", str(tmp_path), compute_profile="development", project_root=str(tmp_path))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        for button in ("_draft", "_highlights"):
            assert client.post(f"/populate/{button}", data={"index": "smith"}).status_code == 200
        reviewer = app.state.reviewer
        assert reviewer.get_value("generalComments") == "A draft"
        assert reviewer.get_value("detailedComments") == "marks in smith.pdf"
    ((prompt, settings),) = sent
    assert prompt == "text of pdfs/smith.pdf"
    assert settings["model"] == "gpt-4o-mini" and "academic reviewer" in settings["system_prompt"]


def test_the_compute_guide_runs(tmp_path, candidates):
    guide = ROOT / "docs/usage/compute.rst"
    entries = [b for b in _blocks(guide, "yaml") if "named_entities" in b or "review_score" in b]
    assert len(entries) == 2
    (own,) = [b for b in _blocks(guide, "python") if "@candidate" in b]
    (tmp_path / "_compute").mkdir()
    (tmp_path / "_compute/__init__.py").write_text(own)
    (tmp_path / "in.csv").write_text("Name,review_text,Clarity,Impact\na,Good work. Very clear.,2,4\n")
    compute = entries[0] + entries[1].replace("compute:\n", "")
    (tmp_path / "_referia.yml").write_text(
        "referia_config_version: 2\ntitle: t\n"
        "input: {type: csv, filename: in.csv, index: Name}\n"
        "output: {type: csv, filename: out.csv, index: Name, "
        "columns: [wordCount, summary, people, longEnough, total]}\n"
        "review: [{type: Text, field: summary}]\n" + compute
    )
    app = create_app("_referia.yml", str(tmp_path), compute_profile="development", project_root=str(tmp_path))
    with TestClient(app):
        reviewer = app.state.reviewer
        assert reviewer.get_value("wordCount") == 4
        assert not reviewer.get_value("longEnough")
        assert reviewer.get_value("total") == pytest.approx(0.7 * 2 + 0.3 * 4)
