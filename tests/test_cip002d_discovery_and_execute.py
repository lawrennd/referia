"""Tests for CIP-002D foundation: inherit pipeline discovery and execute key checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from referia.assess.compute.pipeline import (
    compose_pipeline_manifest,
    discover_pipeline_edges,
)
from referia.assess.web_review import WebReviewer
from referia.check import _check_one, format_text, scan_configs
from referia.cli import main as cli_main
from referia.config.interface import Interface


# ---------------------------------------------------------------------------
# Task 1: discover_pipeline_edges — inherit edges, topological order, cycles
# ---------------------------------------------------------------------------


class TestDiscoverPipelineInherit:
    def test_linear_inherit_chain_reorders_parents_first(self):
        stages = [
            {
                "id": "03_cluster",
                "meta": {
                    "inherit": {"directory": ".", "filename": "02_extract.md"}
                },
            },
            {
                "id": "02_extract",
                "meta": {
                    "inherit": {"directory": ".", "filename": "01_chunk.md"}
                },
            },
            {"id": "01_chunk", "meta": {}},
        ]
        found = discover_pipeline_edges(stages=stages)
        assert found["stages"] == ["01_chunk", "02_extract", "03_cluster"]
        inh_edges = [e for e in found["edges"] if e["via"] == "inherit"]
        assert [(e["from"], e["to"]) for e in inh_edges] == [
            ("02_extract", "03_cluster"),
            ("01_chunk", "02_extract"),
        ]
        for edge in inh_edges:
            assert edge["write_role"] == "inherit"
            assert edge["read_role"] == "inherit"

    def test_diamond_inherit_deterministic_tie_break(self):
        stages = [
            {"id": "d", "meta": {"inherit": [
                {"directory": ".", "filename": "b.md"},
                {"directory": ".", "filename": "c.md"},
            ]}},
            {"id": "b", "meta": {"inherit": {"directory": ".", "filename": "a.md"}}},
            {"id": "c", "meta": {"inherit": {"directory": ".", "filename": "a.md"}}},
            {"id": "a", "meta": {}},
        ]
        found = discover_pipeline_edges(stages=stages)
        assert found["stages"] == ["a", "b", "c", "d"]

    def test_dialogue_study_layout_keeps_store_and_inherit_edges(
        self, tmp_path: Path
    ):
        """Model dods-pub-dialogue: 12 inherit links + 2 store edges; 02_extract before 02_embed."""
        specs: list[tuple[str, str]] = [
            ("00_fetch", "output:\n  directory: _data/corpus\n  filename: raw.yml\n"),
            (
                "01_chunk",
                "inherit:\n  directory: .\n  filename: 00_fetch.md\n"
                "output:\n  directory: _data/corpus\n  filename: chunks.yml\n",
            ),
            # Note: 02_embed sorts alphabetically BEFORE 02_extract ('m' < 'x'),
            # yet inherits from 02_extract so topological order must swap them.
            (
                "02_embed",
                "inherit:\n  directory: .\n  filename: 02_extract.md\n"
                "output:\n  directory: _data/corpus\n  filename: embeddings.yml\n",
            ),
            (
                "02_extract",
                "inherit:\n  directory: .\n  filename: 01_chunk.md\n"
                "output:\n  directory: _data/corpus\n  filename: phrases.yml\n",
            ),
            (
                "03_cluster",
                "inherit:\n  directory: .\n  filename: 02_embed.md\n"
                "phrases:\n  directory: _data/corpus\n  filename: embeddings.yml\n"
                "output:\n  directory: _data/corpus\n  filename: clusters.yml\n",
            ),
            (
                "04_grain",
                "inherit:\n  directory: .\n  filename: 03_cluster.md\n"
                "output:\n  directory: _data/corpus\n  filename: lenses.yml\n",
            ),
            (
                "05_shared",
                "inherit:\n  directory: .\n  filename: 04_grain.md\n"
                "grain:\n  directory: _data/corpus\n  filename: lenses.yml\n"
                "output:\n  directory: _data/corpus\n  filename: shared.yml\n",
            ),
            ("06_distance", "inherit:\n  directory: .\n  filename: 05_shared.md\n"),
            ("07_fingerprint", "inherit:\n  directory: .\n  filename: 06_distance.md\n"),
            ("08_temporal", "inherit:\n  directory: .\n  filename: 07_fingerprint.md\n"),
            ("09_synthesis", "inherit:\n  directory: .\n  filename: 08_temporal.md\n"),
            ("10_audit", "inherit:\n  directory: .\n  filename: 09_synthesis.md\n"),
            ("11_multiverse", "inherit:\n  directory: .\n  filename: 10_audit.md\n"),
        ]
        for sid, body in specs:
            (tmp_path / f"{sid}.md").write_text(
                f"---\nlayout: referia\ntitle: {sid}\npermalink: /{sid}/\n{body}---\n",
                encoding="utf-8",
            )

        found = discover_pipeline_edges(tmp_path)
        inh_edges = [e for e in found["edges"] if e["via"] == "inherit"]
        store_edges = [e for e in found["edges"] if e["via"] != "inherit"]
        assert len(inh_edges) == 12
        assert len(store_edges) == 2
        assert {(e["from"], e["to"]) for e in store_edges} == {
            ("02_embed", "03_cluster"),
            ("04_grain", "05_shared"),
        }
        stages = found["stages"]
        assert stages.index("02_extract") < stages.index("02_embed")
        assert stages[0] == "00_fetch"
        assert stages[-1] == "11_multiverse"

        manifest = compose_pipeline_manifest(tmp_path)
        node_ids = [n["id"] for n in manifest["nodes"]]
        assert node_ids.index("02_extract") < node_ids.index("02_embed")

    def test_directory_based_stage_paths_resolve_relative_inherit(
        self, tmp_path: Path
    ):
        s1 = tmp_path / "01_chunk" / "_referia.yml"
        s2 = tmp_path / "02_extract" / "_referia.yml"
        s1.parent.mkdir()
        s2.parent.mkdir()
        s1.write_text("title: Chunk\n", encoding="utf-8")
        s2.write_text("title: Extract\n", encoding="utf-8")

        found = discover_pipeline_edges(
            stages=[
                {
                    "id": "02_extract",
                    "path": str(s2),
                    "meta": {"inherit": {"directory": "../01_chunk"}},
                },
                {
                    "id": "01_chunk",
                    "path": str(s1),
                    "meta": {},
                },
            ]
        )
        assert found["stages"] == ["01_chunk", "02_extract"]
        assert found["edges"] == [
            {
                "from": "01_chunk",
                "to": "02_extract",
                "via": "inherit",
                "write_role": "inherit",
                "read_role": "inherit",
            }
        ]

    def test_cycle_in_inherit_raises_naming_cycle(self):
        stages = [
            {"id": "a", "meta": {"inherit": {"directory": ".", "filename": "b.md"}}},
            {"id": "b", "meta": {"inherit": {"directory": ".", "filename": "a.md"}}},
        ]
        with pytest.raises(ValueError, match=r"cycle.*a -> b -> a"):
            discover_pipeline_edges(stages=stages)

    def test_self_inherit_raises_cycle(self):
        stages = [
            {"id": "a", "meta": {"inherit": {"directory": ".", "filename": "a.md"}}},
        ]
        with pytest.raises(ValueError, match=r"cycle.*a -> a"):
            discover_pipeline_edges(stages=stages)

    def test_mixed_store_and_inherit_cycle_raises(self):
        stages = [
            {
                "id": "a",
                "meta": {
                    "inherit": {"directory": ".", "filename": "b.md"},
                    "output": {"directory": "_data", "filename": "s.yml"},
                },
            },
            {
                "id": "b",
                "meta": {
                    "grounds": {"directory": "_data", "filename": "s.yml"},
                },
            },
        ]
        with pytest.raises(ValueError, match=r"cycle.*a -> b -> a"):
            discover_pipeline_edges(stages=stages)


# ---------------------------------------------------------------------------
# Task 3: execute key — non-inheritance, WebReviewer lookup, referia check
# ---------------------------------------------------------------------------


class TestExecuteInheritanceAndLookup:
    def test_execute_is_never_inherited_even_with_reuse_or_append(
        self, tmp_path: Path
    ):
        parent_dir = tmp_path / "parent"
        child_dir = tmp_path / "child"
        reuse_dir = tmp_path / "reuse_child"
        own_dir = tmp_path / "own_child"
        for d in (parent_dir, child_dir, reuse_dir, own_dir):
            d.mkdir()
        (parent_dir / "items.yml").write_text("- id: r1\n  x: hello\n", encoding="utf-8")

        (parent_dir / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "title: Parent\n"
            "input:\n"
            "  type: local\n"
            "  index: id\n"
            "  filename: items.yml\n"
            "review:\n"
            "  - type: PopulateButton\n"
            "    field: parent_btn\n"
            "execute:\n"
            "  - parent_btn\n",
            encoding="utf-8",
        )
        (child_dir / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "title: Child\n"
            "inherit:\n"
            "  directory: ../parent\n",
            encoding="utf-8",
        )
        (reuse_dir / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "title: ReuseChild\n"
            "inherit:\n"
            "  directory: ../parent\n"
            "  reuse:\n"
            "    - execute\n"
            "  append:\n"
            "    - execute\n",
            encoding="utf-8",
        )
        (own_dir / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "title: OwnChild\n"
            "inherit:\n"
            "  directory: ../parent\n"
            "  append:\n"
            "    - execute\n"
            "review:\n"
            "  - type: PopulateButton\n"
            "    field: child_btn\n"
            "execute:\n"
            "  - child_btn\n",
            encoding="utf-8",
        )

        parent_iface = Interface.from_file(
            user_file=["_referia.yml"], directory=str(parent_dir), unbounded_paths=True
        )
        assert parent_iface.execute_fields() == ["parent_btn"]

        child_iface = Interface.from_file(
            user_file=["_referia.yml"], directory=str(child_dir), unbounded_paths=True
        )
        assert "execute" not in child_iface
        assert child_iface.get("execute") is None
        assert child_iface.execute_fields() == []

        reuse_iface = Interface.from_file(
            user_file=["_referia.yml"], directory=str(reuse_dir), unbounded_paths=True
        )
        assert "execute" not in reuse_iface
        assert reuse_iface.execute_fields() == []

        own_iface = Interface.from_file(
            user_file=["_referia.yml"], directory=str(own_dir), unbounded_paths=True
        )
        assert own_iface["execute"] == ["child_btn"]
        assert own_iface.execute_fields() == ["child_btn"]

    def test_web_reviewer_resolves_nested_section_and_template_buttons(
        self, tmp_path: Path
    ):
        (tmp_path / "items.yml").write_text(
            "- id: r1\n  text: alpha\n  summary: ''\n  label: ''\n",
            encoding="utf-8",
        )
        (tmp_path / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "title: Stage\n"
            "input:\n"
            "  type: yaml\n"
            "  index: id\n"
            "  filename: items.yml\n"
            "templates:\n"
            "  pop_tpl:\n"
            "    pattern:\n"
            "      - type: PopulateButton\n"
            "        field: '%btn_field%'\n"
            "        args:\n"
            "          description: 'Run %btn_field%'\n"
            "review:\n"
            "  - type: Section\n"
            "    title: Cluster step\n"
            "    entries:\n"
            "      - type: PopulateButton\n"
            "        field: summary\n"
            "        args:\n"
            "          description: Summarise\n"
            "  - template: pop_tpl\n"
            "    instances:\n"
            "      - btn_field: label\n"
            "execute:\n"
            "  - summary\n"
            "  - label\n",
            encoding="utf-8",
        )
        reviewer = WebReviewer("_referia.yml", str(tmp_path))
        assert reviewer.execute_fields() == ["summary", "label"]
        specs = reviewer.resolve_execute_specs()
        assert [s["field"] for s in specs] == ["summary", "label"]
        assert all(s["type"] == "PopulateButton" for s in specs)

    def test_web_reviewer_resolve_execute_specs_raises_on_unknown(
        self, tmp_path: Path
    ):
        (tmp_path / "items.yml").write_text("- id: r1\n  text: alpha\n", encoding="utf-8")
        (tmp_path / "_referia.yml").write_text(
            "referia_config_version: 2\n"
            "input:\n"
            "  type: yaml\n"
            "  index: id\n"
            "  filename: items.yml\n"
            "review:\n"
            "  - type: Textarea\n"
            "    field: text\n"
            "execute:\n"
            "  - text\n",
            encoding="utf-8",
        )
        reviewer = WebReviewer("_referia.yml", str(tmp_path))
        with pytest.raises(KeyError, match="text"):
            reviewer.resolve_execute_specs()


class TestCheckExecuteValidation:
    def test_check_passes_valid_nested_and_templated_execute(
        self, tmp_path: Path
    ):
        yml = tmp_path / "_referia.yml"
        yml.write_text(
            "referia_config_version: 2\n"
            "templates:\n"
            "  btn_tpl:\n"
            "    pattern:\n"
            "      - type: PopulateButton\n"
            "        field: '%target%'\n"
            "review:\n"
            "  - type: Section\n"
            "    title: Main\n"
            "    entries:\n"
            "      - type: PopulateButton\n"
            "        field: fit_kmeans_by_kind\n"
            "  - template: btn_tpl\n"
            "    instances:\n"
            "      - target: label_clusters_llm\n"
            "execute:\n"
            "  - fit_kmeans_by_kind\n"
            "  - label_clusters_llm\n",
            encoding="utf-8",
        )
        res = _check_one(yml, tmp_path)
        assert res["ok"] is True
        assert res["error"] is None

    def test_check_fails_unknown_execute_button_and_cli_nonzero(
        self, tmp_path: Path
    ):
        yml = tmp_path / "_referia.yml"
        yml.write_text(
            "referia_config_version: 2\n"
            "review:\n"
            "  - type: PopulateButton\n"
            "    field: _embed\n"
            "  - type: Textarea\n"
            "    field: notes\n"
            "execute:\n"
            "  - _embed\n"
            "  - notes\n"
            "  - missing_btn\n",
            encoding="utf-8",
        )
        res = _check_one(yml, tmp_path)
        assert res["ok"] is False
        assert res["category"] == "unknown_execute_button"
        assert "notes" in res["error"]
        assert "missing_btn" in res["error"]
        assert "_embed" in (res["suggested_fix"] or "")
        assert res["line"] == 7

        results = scan_configs(str(tmp_path))
        text = format_text(results, str(tmp_path))
        assert "unknown_execute_button" in text
        with pytest.raises(SystemExit) as exc_info:
            cli_main(["check", "--root", str(tmp_path)])
        assert exc_info.value.code == 1

    @pytest.mark.parametrize(
        "bad_block",
        [
            "execute: _embed\n",
            "execute:\n  foo: bar\n",
            "execute:\n  - 123\n",
            "execute:\n  - ''\n",
        ],
    )
    def test_check_fails_malformed_execute_values(
        self, tmp_path: Path, bad_block: str
    ):
        yml = tmp_path / "_referia.yml"
        yml.write_text(
            "referia_config_version: 2\n" + bad_block,
            encoding="utf-8",
        )
        res = _check_one(yml, tmp_path)
        assert res["ok"] is False
        assert res["category"] == "invalid_execute"

    def test_check_permalink_mode_validates_execute(self, tmp_path: Path):
        (tmp_path / "_config.yml").write_text(
            "referia:\n  urls: permalink\n", encoding="utf-8"
        )
        (tmp_path / "03_cluster.md").write_text(
            "---\n"
            "layout: referia\n"
            "referia_config_version: 2\n"
            "title: Cluster\n"
            "permalink: /03_cluster/\n"
            "review:\n"
            "  - type: PopulateButton\n"
            "    field: fit_kmeans_by_kind\n"
            "execute:\n"
            "  - typo_button\n"
            "---\n"
            "# Cluster stage\n",
            encoding="utf-8",
        )
        results = scan_configs(str(tmp_path))
        assert len(results) == 1
        assert results[0]["ok"] is False
        assert results[0]["category"] == "unknown_execute_button"


# ---------------------------------------------------------------------------
# Edge cases: inherit resolution fallbacks, toposort filtering, error paths
# ---------------------------------------------------------------------------


class TestInheritResolutionFallbacks:
    def test_toposort_ignores_unknown_self_and_duplicate_edges(self):
        from referia.assess.compute.pipeline import _toposort_stages

        edges = [
            {"from": "a", "to": "zz"},
            {"from": "a", "to": "a"},
            {"from": "b", "to": "a"},
            {"from": "b", "to": "a"},
        ]
        assert _toposort_stages(["a", "b", "a"], edges) == ["b", "a"]

    def test_filename_without_suffix_resolves_md_stage_path(self, tmp_path: Path):
        a = tmp_path / "a.md"
        b = tmp_path / "b.md"
        a.write_text("", encoding="utf-8")
        b.write_text("", encoding="utf-8")
        found = discover_pipeline_edges(
            stages=[
                {
                    "id": "b",
                    "path": str(b),
                    "meta": {"inherit": {"directory": ".", "filename": "a"}},
                },
                {"id": "a", "path": str(a), "meta": {}},
            ]
        )
        assert found["stages"] == ["a", "b"]

    def test_root_used_as_base_dir_when_stage_has_no_path(self, tmp_path: Path):
        found = discover_pipeline_edges(
            tmp_path,
            stages=[
                {"id": "b", "meta": {"inherit": {"directory": ".", "filename": "a.md"}}},
                {"id": "a", "meta": {}},
            ],
        )
        assert found["stages"] == ["a", "b"]

    def test_path_resolution_oserror_falls_back_to_stem(self, monkeypatch):
        import pathlib

        def _raise(self, *args, **kwargs):
            raise OSError("unresolvable")

        monkeypatch.setattr(pathlib.Path, "resolve", _raise)
        found = discover_pipeline_edges(
            stages=[
                {
                    "id": "b",
                    "path": "/nowhere/b.md",
                    "meta": {"inherit": {"directory": ".", "filename": "a.md"}},
                },
                {"id": "a", "path": "/nowhere/a.md", "meta": {}},
            ]
        )
        assert found["stages"] == ["a", "b"]

    def test_id_based_fallbacks_for_directory_and_filename_specs(self):
        stages = [
            {"id": "sub/a", "meta": {}},
            {"id": "a2", "meta": {}},
            {"id": "stage_x", "meta": {}},
            {"id": "stage_y", "meta": {}},
            {"id": "c1", "meta": {"inherit": {"directory": "sub", "filename": "a.md"}}},
            {"id": "c2", "meta": {"inherit": {"directory": "other", "filename": "a2.md"}}},
            {"id": "c3", "meta": {"inherit": [
                {"directory": "stage_x"},
                {"directory": "stage_x"},
            ]}},
            {"id": "c4", "meta": {"inherit": {"directory": "../grp/stage_y"}}},
            {"id": "c5", "meta": {"inherit": {"directory": "nowhere"}}},
            {"id": "c6", "meta": {"inherit": {"directory": "."}}},
        ]
        found = discover_pipeline_edges(stages=stages)
        inh = {(e["from"], e["to"]) for e in found["edges"] if e["via"] == "inherit"}
        assert inh == {
            ("sub/a", "c1"),
            ("a2", "c2"),
            ("stage_x", "c3"),
            ("stage_y", "c4"),
        }
        assert sum(1 for e in found["edges"] if e["to"] == "c3") == 1


class TestExecuteFieldErrorPaths:
    @pytest.mark.parametrize(
        "raw, match",
        [
            ("_embed", "must be a list"),
            (["ok", ""], "non-empty strings"),
            ([3], "non-empty strings"),
        ],
    )
    def test_interface_execute_fields_rejects_malformed(
        self, tmp_path: Path, raw, match
    ):
        iface = Interface(
            data={"referia_config_version": 2, "execute": raw},
            directory=str(tmp_path),
            user_file="_referia.yml",
            unbounded_paths=True,
        )
        with pytest.raises(ValueError, match=match):
            iface.execute_fields()

    def test_interface_execute_fields_strips_names(self, tmp_path: Path):
        iface = Interface(
            data={"referia_config_version": 2, "execute": [" a ", "b"]},
            directory=str(tmp_path),
            user_file="_referia.yml",
            unbounded_paths=True,
        )
        assert iface.execute_fields() == ["a", "b"]

    @staticmethod
    def _stub_reviewer(data):
        from types import SimpleNamespace

        reviewer = object.__new__(WebReviewer)
        reviewer._interface = SimpleNamespace(_data=data)
        return reviewer

    def test_web_reviewer_fallback_without_interface_method(self):
        assert self._stub_reviewer({}).execute_fields() == []
        assert self._stub_reviewer(None).execute_fields() == []
        assert self._stub_reviewer({"execute": [" a "]}).execute_fields() == ["a"]
        assert self._stub_reviewer({}).resolve_execute_specs() == []
        with pytest.raises(ValueError, match="must be a list"):
            self._stub_reviewer({"execute": None}).execute_fields()
        with pytest.raises(ValueError, match="non-empty strings"):
            self._stub_reviewer({"execute": [""]}).execute_fields()


class TestCheckExecuteEdgeCases:
    def test_empty_execute_list_passes(self, tmp_path: Path):
        yml = tmp_path / "_referia.yml"
        yml.write_text("referia_config_version: 2\nexecute: []\n", encoding="utf-8")
        assert _check_one(yml, tmp_path)["ok"] is True

    def test_execute_without_review_reports_no_buttons(self, tmp_path: Path):
        yml = tmp_path / "_referia.yml"
        yml.write_text(
            "referia_config_version: 2\nexecute:\n  - _embed\n", encoding="utf-8"
        )
        res = _check_one(yml, tmp_path)
        assert res["category"] == "unknown_execute_button"
        assert "declares no PopulateButton" in res["suggested_fix"]

    def test_interface_expansion_failure_falls_back_to_raw_review(
        self, tmp_path: Path, monkeypatch
    ):
        import referia.config.interface as iface_mod

        def _boom(*args, **kwargs):
            raise RuntimeError("expansion failed")

        monkeypatch.setattr(iface_mod, "Interface", _boom)
        yml = tmp_path / "_referia.yml"
        yml.write_text(
            "referia_config_version: 2\n"
            "review:\n"
            "  - type: PopulateButton\n"
            "    field: _embed\n"
            "execute:\n"
            "  - _embed\n",
            encoding="utf-8",
        )
        from referia.check import _stage_populate_button_fields
        import yaml

        data = yaml.safe_load(yml.read_text(encoding="utf-8"))
        assert _stage_populate_button_fields(data, yml) == {"_embed"}

    def test_find_top_level_key_context_missing_key(self):
        from referia.check import _find_top_level_key_context

        assert _find_top_level_key_context("title: x\n", "execute") == (None, [])
