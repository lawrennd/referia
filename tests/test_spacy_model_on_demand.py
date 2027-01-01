"""referia installs from PyPI, and works without the spaCy model until it is needed.

Backlog: 2027-01-01_spacy-model-blocks-pypi-release.
"""
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import spacy

from referia.util import text

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


@pytest.fixture
def no_model(monkeypatch):
    def load(name, **kwargs):
        raise OSError(f"[E050] Can't find model '{name}'.")

    monkeypatch.setattr(spacy, "load", load)
    monkeypatch.setattr(spacy.util, "is_package", lambda name: False)
    text._spacy_model.cache_clear()
    yield
    text._spacy_model.cache_clear()


def test_referia_imports_without_the_model():
    code = (
        "import spacy\n"
        "def load(name, **kwargs):\n"
        "    raise OSError('no model')\n"
        "spacy.load = load\n"
        "import referia, referia.cli, referia.util.text\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr[-500:]


@pytest.mark.parametrize(
    "function",
    ["word_count", "sentence_split", "named_entities", "text_summarizer"],
)
def test_missing_model_error_says_how_to_install_it(no_model, function):
    with pytest.raises(ImportError, match="python -m spacy download en_core_web_sm"):
        getattr(text, function)("Some text.")


def test_functions_that_do_not_need_the_model_still_work(no_model):
    assert text.paragraph_split("a\n\nb", "\n\n") == ["a", "b"]


def test_a_model_that_is_installed_but_broken_keeps_its_own_error(monkeypatch):
    def load(name, **kwargs):
        raise OSError("[E053] Could not read config file")

    monkeypatch.setattr(spacy, "load", load)
    monkeypatch.setattr(spacy.util, "is_package", lambda name: True)
    text._spacy_model.cache_clear()
    with pytest.raises(OSError, match="E053"):
        text.word_count("Some text.")
    text._spacy_model.cache_clear()


def test_model_is_loaded_once(monkeypatch):
    calls = []
    real = spacy.load

    def load(name, **kwargs):
        calls.append(name)
        return real(name, **kwargs)

    monkeypatch.setattr(spacy, "load", load)
    text._spacy_model.cache_clear()
    assert text.word_count("Two words.") == 2
    assert text.sentence_split("One. Two.") == ["One.", "Two."]
    assert calls == ["en_core_web_sm"]


def test_package_has_no_direct_references():
    """PyPI refuses a package that depends on a web address."""
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"].values()
    requirements = project["dependencies"] + [r for extra in extras for r in extra]
    assert [r for r in requirements if "@" in r] == []


@pytest.mark.parametrize("name", ["lynguine", "vongole"])
def test_package_sets_a_minimum_version(name):
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    found = [r for r in project["dependencies"] if r.startswith(name)]
    assert len(found) == 1 and ">=" in found[0]
