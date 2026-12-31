"""Compute wrappers that load study stores for sequence / multiverse."""

from pathlib import Path
from unittest.mock import patch

from referia.assess.compute import Compute


class _Iface:
    def __init__(self, directory: str, info_dir: str = "info", **stores):
        self.directory = directory
        self._info_dir = info_dir
        self._stores = stores

    def get(self, key, default=None):
        if key in self._stores:
            return self._stores[key]
        if key == "input":
            return {"directory": self._info_dir, "filename": "constants.yml"}
        return default


def _compute(tmp_path: Path) -> tuple[Compute, Path]:
    info = tmp_path / "info"
    info.mkdir()
    compute = Compute({"input": {}})
    compute._interface = _Iface(str(tmp_path))
    return compute, info


def test_study_files_dir_and_resolve_files_root(tmp_path: Path):
    compute, _info = _compute(tmp_path)
    assert compute._study_files_dir() == (tmp_path / "files").resolve()
    abs_root = tmp_path / "elsewhere"
    abs_root.mkdir()
    assert compute._resolve_files_root(str(abs_root)) == abs_root
    assert compute._resolve_files_root("files") == (tmp_path / "files").resolve()
    compute._interface.directory = None
    assert compute._resolve_files_root("files").name == "files"
    assert Compute({"input": {}})._study_files_dir() is None


def test_coded_phrase_rows_joins_grounds(tmp_path: Path):
    import pytest

    compute, info = _compute(tmp_path)
    (info / "phrases.yml").write_text(
        "- phrase_id: p1\n  phrase: rules\n- phrase_id: p2\n  phrase: skip\n",
        encoding="utf-8",
    )
    (info / "grounds.yml").write_text(
        "- phrase_id: p1\n  basis: personal_experience\n",
        encoding="utf-8",
    )
    compute._interface = _Iface(
        str(tmp_path),
        phrases={
            "type": "yaml",
            "directory": "info",
            "filename": "phrases.yml",
        },
        grounds={
            "type": "yaml",
            "directory": "info",
            "filename": "grounds.yml",
        },
    )
    rows = compute._coded_phrase_rows()
    assert len(rows) == 1
    assert rows[0]["basis"] == "personal_experience"
    with pytest.raises(ValueError, match="refuse undeclared"):
        Compute({"input": {}})._coded_phrase_rows()


def test_docx_paragraphs_import_and_read_errors(tmp_path: Path):
    compute, _info = _compute(tmp_path)
    dummy = tmp_path / "x.docx"
    dummy.write_bytes(b"not a docx")
    assert compute._docx_paragraphs(dummy) is None

    real_import = __import__

    def _import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "docx" or (fromlist and name == "docx"):
            raise ImportError("docx missing")
        return real_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=_import):
        assert compute._docx_paragraphs(dummy) is None

    class _Doc:
        def __init__(self, *_a, **_k):
            self.paragraphs = [type("P", (), {"text": "hello"})()]

    fake_docx = type("mod", (), {"Document": _Doc})
    with patch.dict("sys.modules", {"docx": fake_docx}):
        assert compute._docx_paragraphs(dummy) == ["hello"]


def test_rebuild_speaker_turns_from_files_root(tmp_path: Path):
    compute, info = _compute(tmp_path)
    (info / "documents.yml").write_text(
        "- filename: workshops/a.docx\n  format: workshop\n  round: spring_2026\n"
        "- filename: workshops/gone.docx\n  format: workshop\n  round: spring_2026\n"
        "- filename: chatbot/x.docx\n  format: chatbot\n  round: spring_2026\n",
        encoding="utf-8",
    )
    workshops = tmp_path / "files" / "workshops"
    workshops.mkdir(parents=True)
    (workshops / "a.docx").write_bytes(b"fake")
    compute._interface = _Iface(
        str(tmp_path),
        roster={
            "type": "yaml",
            "directory": "info",
            "filename": "documents.yml",
        },
    )

    def _paras(path):
        if Path(path).name == "a.docx":
            return ["Speaker 1: welcome", "Speaker 2: I saw this last year"]
        raise OSError("unreadable")

    compute._docx_paragraphs = _paras
    turns, md, n = compute._run_rebuild_speaker_turns(
        facilitator_names="Alex, Sam",
        files_root="files",
    )
    assert n == 2
    assert "I saw this" not in md
    assert turns[0]["facilitator"] is True

    preloaded, _md, n2 = compute._run_rebuild_speaker_turns(
        documents=[
            {
                "filename": "workshops/a.docx",
                "format": "workshop",
                "round": "spring_2026",
            }
        ],
        paragraphs_by_filename={
            "workshops/a.docx": ["Speaker 2: hello there"]
        },
    )
    assert n2 == 1
    assert preloaded[0]["speaker"] == "s2"


def test_stories_follow_stories_loads_turns_and_grounds(tmp_path: Path):
    compute, info = _compute(tmp_path)
    (info / "turns.yml").write_text(
        "- doc_id: workshops/a.docx\n  turn_i: 0\n  speaker: s2\n"
        "  facilitator: false\n  text: I saw this last year\n"
        "  round: spring_2026\n",
        encoding="utf-8",
    )
    (info / "grounds.yml").write_text(
        "- doc_id: workshops/a.docx\n  quote: I saw this last year\n"
        "  basis: personal_experience\n  format: workshop\n"
        "  round: spring_2026\n  unit_id: workshops/a.docx::c0003\n",
        encoding="utf-8",
    )
    compute._interface = _Iface(
        str(tmp_path),
        turns={
            "type": "yaml",
            "directory": "info",
            "filename": "turns.yml",
        },
        grounds={
            "type": "yaml",
            "directory": "info",
            "filename": "grounds.yml",
        },
    )
    rows, md, n = compute._run_stories_follow_stories(
        n_shuffles=8, seed=0, lookbacks=[1]
    )
    assert n == 1
    assert rows == [] or "lookback" in rows[0]
    assert "I saw this" not in md


def test_analysis_multiverse_loads_coded_phrases(tmp_path: Path):
    compute, info = _compute(tmp_path)
    (info / "phrases.yml").write_text(
        "- phrase_id: p1\n  format: workshop\n  doc_id: workshops/a.docx\n"
        "  round: spring_2026\n  session_type: breakout\n"
        "  quote_support: 1.0\n  unit_id: workshops/a.docx::c0003\n"
        "  extract_text: 'Speaker 2: a line'\n  lens: T0\n"
        "- phrase_id: p2\n  format: chatbot\n  doc_id: autumn_2025::1\n"
        "  round: autumn_2025\n  session_type: chatbot\n"
        "  quote_support: 1.0\n  unit_id: autumn_2025::1::c0003\n"
        "  extract_text: principle\n  lens: T1\n",
        encoding="utf-8",
    )
    (info / "grounds.yml").write_text(
        "- phrase_id: p1\n  basis: personal_experience\n"
        "- phrase_id: p2\n  basis: principle\n",
        encoding="utf-8",
    )
    compute._interface = _Iface(
        str(tmp_path),
        phrases={
            "type": "yaml",
            "directory": "info",
            "filename": "phrases.yml",
        },
        grounds={
            "type": "yaml",
            "directory": "info",
            "filename": "grounds.yml",
        },
    )
    summary, md, n_cfg = compute._run_analysis_multiverse(n_jsd_shuffles=0)
    assert n_cfg > 0
    assert summary
    assert "1080 populate-all" in md

    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    empty_compute, _ = _compute(empty_root)
    empty_compute._interface = _Iface(
        str(empty_root),
        phrases={
            "type": "yaml",
            "directory": "info",
            "filename": "phrases.yml",
        },
        grounds={
            "type": "yaml",
            "directory": "info",
            "filename": "grounds.yml",
        },
    )
    _summary, hint, z = empty_compute._run_analysis_multiverse()
    assert z == 0
    assert "07_grounds" in hint


def test_load_info_yaml_requires_declaration_and_caches(tmp_path: Path):
    import pytest

    compute, info = _compute(tmp_path)
    with pytest.raises(ValueError, match="refuse undeclared"):
        compute._load_info_yaml_rows("nope.yml")
    path = info / "turns.yml"
    path.write_text("- turn_id: a\n", encoding="utf-8")
    compute._interface = _Iface(
        str(tmp_path),
        turns={
            "type": "yaml",
            "directory": "info",
            "filename": "turns.yml",
            "index": "turn_id",
        },
    )
    first = compute._load_info_yaml_rows("turns.yml")
    assert first[0]["turn_id"] == "a"
    assert compute._load_info_yaml_rows("turns.yml") is first
    real_exists = Path.exists
    real_stat = Path.stat

    def _exists(self):
        if self.name == "turns.yml":
            return True
        return real_exists(self)

    def _stat(self, *args, **kwargs):
        if self.name == "turns.yml":
            raise OSError("gone")
        return real_stat(self, *args, **kwargs)

    compute._info_yaml_cache = {}
    with patch.object(Path, "exists", _exists), patch.object(Path, "stat", _stat):
        assert compute._load_info_yaml_rows("turns.yml") == []


def test_registry_wave2_sequence_multiverse_python_only():
    """CIP-0028 Wave 2: remaining C drivers off YAML; pipeline B admitted.

    ``run_rebuild_speaker_turns`` is vongole CIP-0006 Wave 1 (YAML-callable), and
    ``run_stories_follow_stories`` is vongole CIP-0010.
    """
    names = {e["name"] for e in Compute({"input": {}})._compute_functions_list()}
    assert "run_rebuild_speaker_turns" in names
    assert "run_stories_follow_stories" in names
    assert "run_analysis_multiverse" not in names
    assert "pipeline_dag_figure" in names
    assert "pipeline_stage_params_md" in names


def test_pipeline_manifest_path_and_load(tmp_path: Path):
    compute, info = _compute(tmp_path)
    assert compute._pipeline_manifest_path() is None
    assert compute._load_pipeline_manifest() == {
        "nodes": [],
        "edges": [],
        "source": "empty",
    }

    (info / "pipeline.yml").write_text(
        "nodes:\n  - id: a\n    parameters:\n      - key: n_boot\n"
        "        cost_class: aggregate\n        multiverse_eligible: true\n"
        "edges: []\n",
        encoding="utf-8",
    )
    path = compute._pipeline_manifest_path()
    assert path is not None and path.name == "pipeline.yml"
    loaded = compute._load_pipeline_manifest()
    assert loaded["nodes"][0]["id"] == "a"

    compute._interface = None
    assert compute._pipeline_manifest_path() is None
    assert compute._study_root() is None
    assert compute._load_pipeline_manifest() == {
        "nodes": [],
        "edges": [],
        "source": "empty",
    }


def test_pipeline_dag_figure_wrapper_paths(tmp_path: Path):
    compute, info = _compute(tmp_path)
    empty = compute._pipeline_dag_figure()
    assert "No pipeline graph" in empty["layout"]["title"]

    (info / "pipeline.yml").write_text(
        "nodes:\n  - id: a\n    title: A\nedges: []\n",
        encoding="utf-8",
    )
    fig = compute._pipeline_dag_figure()
    assert fig["data"]
    assert any(t.get("mode") == "markers+text" for t in fig["data"])

    # Overlay with no nodes and no discovered stages → empty graph.
    (info / "pipeline.yml").write_text(
        "nodes: []\nedges: []\n",
        encoding="utf-8",
    )
    blank = compute._pipeline_dag_figure()
    assert "No pipeline graph" in blank["layout"]["title"]


def test_pipeline_dag_figure_discovers_from_frontmatter(tmp_path: Path):
    compute, info = _compute(tmp_path)
    (tmp_path / "producer.md").write_text(
        "---\nlayout: referia\ntitle: Producer\n"
        "output:\n  directory: info\n  filename: grounds.yml\n---\n",
        encoding="utf-8",
    )
    (tmp_path / "consumer.md").write_text(
        "---\nlayout: referia\ntitle: Consumer\n"
        "grounds:\n  directory: info\n  filename: grounds.yml\n---\n",
        encoding="utf-8",
    )
    (info / "pipeline.yml").write_text(
        "nodes:\n  - id: consumer\n    title: Overlay Consumer\n"
        "    parameters:\n      - key: n_boot\n        cost_class: aggregate\n"
        "        multiverse_eligible: true\nedges: []\n",
        encoding="utf-8",
    )
    fig = compute._pipeline_dag_figure()
    assert "discovered" in fig["layout"]["title"].lower()
    ids = fig["data"][1]["text"]
    assert "producer" in ids and "consumer" in ids
    md = compute._pipeline_stage_params_md(focus_stage="consumer")
    assert "n_boot" in md
    assert "Overlay Consumer" in md


def test_pipeline_stage_params_md_wrapper_paths(tmp_path: Path):
    compute, info = _compute(tmp_path)
    assert "Select a stage" in compute._pipeline_stage_params_md()

    (info / "pipeline.yml").write_text(
        "nodes:\n  - id: a\n    title: Stage A\n    parameters:\n"
        "      - key: seed\n        cost_class: display\n"
        "edges: []\n",
        encoding="utf-8",
    )
    md = compute._pipeline_stage_params_md(focus_stage="a")
    assert "seed" in md
    assert "Stage A" in md

    (info / "pipeline.yml").write_text("nodes: []\nedges: []\n", encoding="utf-8")
    assert "Unknown stage" in compute._pipeline_stage_params_md(focus_stage="a")


def test_pipeline_wrappers_surface_compose_failures(tmp_path: Path):
    compute, _info = _compute(tmp_path)
    with patch(
        "referia.assess.compute.compose_pipeline_manifest",
        side_effect=ValueError("bad overlay"),
    ):
        fig = compute._pipeline_dag_figure()
        assert "Pipeline load failed" in fig["layout"]["title"]
        assert "bad overlay" in fig["layout"]["title"]
        md = compute._pipeline_stage_params_md(focus_stage="a")
        assert "Pipeline load failed" in md
