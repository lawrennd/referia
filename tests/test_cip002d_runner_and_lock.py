"""Unit and integration tests for CIP-002D Tasks 2 & 4:

- Task 2: Shared batch populate runner & dry-run planner (``referia.assess.runner``)
- Task 4: Study-root run lock, page-cache marker & Save guard
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.runner import (
    RUN_LOCK_FILENAME,
    RUN_MARKER_FILENAME,
    RUN_RUNTIME_DIRNAME,
    RunAlreadyActiveError,
    acquire_run_lock,
    bump_run_marker,
    compute_spec_has_external_effect,
    is_stage_unfinished_in_run,
    plan_populate_button,
    populate_compute_effects,
    read_active_run_lock,
    read_run_marker_token,
    read_run_status,
    run_populate_all_rows,
    run_populate_step_batch,
)
from referia.assess.web_review import WebReviewer
from referia.web.app import create_app


def _write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _make_stage_dir(stage_dir: Path, rows: list[dict], *, batch: int = 2) -> Path:
    """Create a real on-disk stage with ``items.json`` input and ``scores.csv`` output."""
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "items.json").write_text(json.dumps(rows), encoding="utf-8")
    return _write_yaml(
        stage_dir / "_referia.yml",
        {
            "referia_config_version": 1,
            "title": "Runner Test Stage",
            "input": {
                "type": "json",
                "filename": "items.json",
                "index": "id",
            },
            "output": {
                "type": "csv",
                "filename": "scores.csv",
                "index": "id",
                "columns": ["copied", "refresh_copied", "notes"],
            },
            "display": {"layout": "inline_list"},
            "filters": [
                {"field": "group", "type": "categorical", "label": "Group"},
            ],
            "review": [
                {"type": "Textarea", "field": "copied"},
                {"type": "Checkbox", "field": "refresh_copied"},
                {"type": "Textarea", "field": "notes"},
                {
                    "type": "PopulateButton",
                    "field": "_copy_btn",
                    "args": {
                        "target": "copied",
                        "description": "Copy source",
                        "batch": batch,
                        "skip_empty": "source_text",
                        "refresh_if": "refresh_copied",
                        "compute": {
                            "field": "copied",
                            "function": "render_liquid",
                            "args": {"template": "{{ source_text }}"},
                            "row_args": {"source_text": "source_text"},
                            "refresh": True,
                        },
                    },
                },
            ],
            "execute": ["_copy_btn"],
        },
    )


# ---------------------------------------------------------------------------
# Task 2: Shared batch populate runner & planner
# ---------------------------------------------------------------------------


class TestRunnerNoFastAPIDependency:
    def test_runner_module_imports_no_fastapi(self):
        runner_file = (
            Path(__file__).resolve().parents[1] / "referia" / "assess" / "runner.py"
        )
        tree = ast.parse(runner_file.read_text(encoding="utf-8"))
        imported_roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
        assert "fastapi" not in imported_roots
        assert "starlette" not in imported_roots


class TestSharedPopulateRunner:
    def test_headless_run_ignores_active_ui_filters_and_batches(
        self, tmp_path: Path
    ) -> None:
        stage_dir = tmp_path / "stage"
        _make_stage_dir(
            stage_dir,
            [
                {"id": "r1", "group": "A", "source_text": "alpha"},
                {"id": "r2", "group": "B", "source_text": "beta"},
                {"id": "r3", "group": "A", "source_text": ""},
                {"id": "r4", "group": "B", "source_text": "delta"},
                {"id": "r5", "group": "A", "source_text": "epsilon"},
            ],
            batch=2,
        )
        reviewer = WebReviewer("_referia.yml", str(stage_dir))
        # Apply an active UI filter restricting working_indices() to group A only.
        reviewer.set_filter_state({"group": ["A"]})
        assert reviewer.working_indices() == ["r1", "r3", "r5"]

        btn_spec = next(
            s for s in reviewer.get_review_specs() if s.get("field") == "_copy_btn"
        )

        # Dry-run plan inspects ALL rows (ignoring UI filter) and flags empty r3.
        plan = plan_populate_button(reviewer, "_copy_btn", btn_spec)
        assert plan.n_total == 5
        assert plan.n_empty_inputs == 1
        assert plan.n_skipped_filled == 0
        assert plan.n_ticked_refresh == 0
        assert plan.n_to_run == 4
        assert plan.indices_to_run == ["r1", "r2", "r4", "r5"]
        assert plan.has_external_effect is False

        batches: list[int] = []
        result = run_populate_all_rows(
            reviewer,
            "_copy_btn",
            btn_spec,
            on_batch=lambda step: batches.append(step.n_ok),
        )
        # 4 non-empty rows with batch=2 -> two batches of 2 rows each.
        assert batches == [2, 2]
        assert result.n_ok == 4
        assert result.n_fail == 0
        assert result.n_empty == 1
        assert result.saved_ok is True

        # Verify persisted output on disk has all 4 rows filled (including group B!).
        saved = pd.read_csv(stage_dir / "scores.csv").set_index("id")
        assert saved.loc["r1", "copied"] == "alpha"
        assert saved.loc["r2", "copied"] == "beta"
        assert saved.loc["r4", "copied"] == "delta"
        assert saved.loc["r5", "copied"] == "epsilon"

    def test_ticked_refresh_if_counts_in_plan_reruns_and_clears_checkbox(
        self, tmp_path: Path
    ) -> None:
        stage_dir = tmp_path / "stage"
        _make_stage_dir(
            stage_dir,
            [
                {"id": "r1", "group": "A", "source_text": "fresh-1"},
                {"id": "r2", "group": "A", "source_text": "fresh-2"},
                {"id": "r3", "group": "A", "source_text": "fresh-3"},
            ],
            batch=10,
        )
        # Pre-seed scores with stale values, ticking refresh_copied only on r2.
        pd.DataFrame(
            [
                {"id": "r1", "copied": "old-1", "refresh_copied": False, "notes": ""},
                {"id": "r2", "copied": "old-2", "refresh_copied": True, "notes": ""},
                {"id": "r3", "copied": "", "refresh_copied": False, "notes": ""},
            ]
        ).to_csv(stage_dir / "scores.csv", index=False)
        reviewer = WebReviewer("_referia.yml", str(stage_dir))
        btn_spec = next(
            s for s in reviewer.get_review_specs() if s.get("field") == "_copy_btn"
        )

        plan = plan_populate_button(reviewer, "_copy_btn", btn_spec)
        assert plan.n_total == 3
        assert plan.n_skipped_filled == 1  # r1
        assert plan.n_ticked_refresh == 1  # r2
        assert plan.n_to_run == 2  # r2 (ticked) + r3 (unfilled)
        assert plan.indices_to_run == ["r2", "r3"]

        res = run_populate_all_rows(reviewer, "_copy_btn", btn_spec)
        assert res.n_ok == 2
        assert res.populated == ["r2", "r3"]

        reviewer.set_index("r1")
        assert reviewer.get_value("copied") == "old-1"
        reviewer.set_index("r2")
        assert reviewer.get_value("copied") == "fresh-2"
        assert bool(reviewer.get_value("refresh_copied")) is False
        reviewer.set_index("r3")
        assert reviewer.get_value("copied") == "fresh-3"

        # Now force_refresh=True reruns r1, r2, and r3 even when already filled
        # AND even if the YAML compute block omitted `refresh: true`!
        btn_no_refresh_flag = {
            **btn_spec,
            "args": {
                **btn_spec["args"],
                "compute": {
                    k: v
                    for k, v in btn_spec["args"]["compute"].items()
                    if k != "refresh"
                },
            },
        }
        plan_force = plan_populate_button(
            reviewer, "_copy_btn", btn_no_refresh_flag, force_refresh=True
        )
        assert plan_force.n_to_run == 3
        res_force = run_populate_all_rows(
            reviewer, "_copy_btn", btn_no_refresh_flag, force_refresh=True
        )
        assert res_force.n_ok == 3
        reviewer.set_index("r1")
        assert reviewer.get_value("copied") == "fresh-1"

    def test_partial_row_failure_does_not_loop_forever_and_preserves_good_rows(
        self,
    ) -> None:
        rows = {
            "a": {"copied": "", "source_text": "ok-a"},
            "b": {"copied": "", "source_text": "boom"},
            "c": {"copied": "", "source_text": "ok-c"},
        }
        cur = {"idx": "a"}

        reviewer = MagicMock()
        reviewer.index_list.return_value = ["a", "b", "c"]
        reviewer.get_index.side_effect = lambda: cur["idx"]
        reviewer.set_index.side_effect = lambda idx: cur.__setitem__("idx", idx)
        reviewer.get_value.side_effect = lambda col: rows[cur["idx"]].get(col)
        reviewer._data = None

        def _fake_run_populate(_spec):
            idx = cur["idx"]
            if idx == "b":
                raise RuntimeError("row b failed")
            rows[idx]["copied"] = f"done-{idx}"

        reviewer.run_populate.side_effect = _fake_run_populate

        btn_spec = {
            "type": "PopulateButton",
            "field": "_btn",
            "args": {
                "target": "copied",
                "batch": 1,
                "compute": {"field": "copied", "function": "copy"},
            },
        }
        errors: list[tuple[str, str]] = []
        res = run_populate_all_rows(
            reviewer,
            "_btn",
            btn_spec,
            on_row_error=lambda exc, f, idx: errors.append((idx, str(exc))),
        )
        assert res.n_ok == 2
        assert res.n_fail == 1
        assert set(res.populated) == {"a", "c"}
        assert list(res.failures.keys()) == ["b"]
        assert errors == [("b", "row b failed")]
        assert rows["a"]["copied"] == "done-a"
        assert rows["c"]["copied"] == "done-c"

    def test_concurrency_dispatches_run_populate_batch(self) -> None:
        rows = {
            "a": {"copied": ""},
            "b": {"copied": ""},
        }
        cur = {"idx": "a"}
        reviewer = MagicMock()
        reviewer.index_list.return_value = ["a", "b"]
        reviewer.get_index.side_effect = lambda: cur["idx"]
        reviewer.set_index.side_effect = lambda idx: cur.__setitem__("idx", idx)
        reviewer.get_value.side_effect = lambda col: rows[cur["idx"]].get(col)
        reviewer._data = None

        def _batch_fn(indices, _spec, *, concurrency):
            assert concurrency == 4
            for i in indices:
                rows[i]["copied"] = f"par-{i}"
            return {}

        reviewer.run_populate_batch.side_effect = _batch_fn
        btn_spec = {
            "type": "PopulateButton",
            "field": "_btn",
            "args": {
                "target": "copied",
                "concurrency": 4,
                "compute": {"field": "copied", "function": "copy"},
            },
        }
        step = run_populate_step_batch(reviewer, "_btn", btn_spec)
        assert step.n_ok == 2
        assert step.populated == ["a", "b"]
        reviewer.run_populate_batch.assert_called_once()

    def test_external_effect_inspection_from_compute_registry(
        self, tmp_path: Path
    ) -> None:
        stage_dir = tmp_path / "stage"
        _make_stage_dir(
            stage_dir, [{"id": "r1", "group": "A", "source_text": "hello"}]
        )
        reviewer = WebReviewer("_referia.yml", str(stage_dir))

        pure_spec = {"field": "copied", "function": "render_liquid"}
        llm_spec = {"field": "copied", "function": "llm_complete"}
        chain_spec = [pure_spec, llm_spec]

        assert compute_spec_has_external_effect(reviewer, pure_spec) is False
        assert compute_spec_has_external_effect(reviewer, llm_spec) is True
        assert compute_spec_has_external_effect(reviewer, chain_spec) is True
        assert "external" in populate_compute_effects(reviewer, llm_spec)


# ---------------------------------------------------------------------------
# Task 4: Study-root lock, page-cache run marker & Save guard
# ---------------------------------------------------------------------------


class TestStudyRootRunLockAndMarker:
    def test_gitignore_ignores_referia_run_dir(self):
        gitignore = (
            Path(__file__).resolve().parents[1] / ".gitignore"
        ).read_text(encoding="utf-8")
        assert ".referia-run/" in gitignore.splitlines()

    def test_acquire_lock_rejects_second_live_run_and_releases_cleanly(
        self, tmp_path: Path
    ) -> None:
        with acquire_run_lock(
            tmp_path,
            stages=["01_parent", "02_child"],
            entry_point="cli",
            run_id="run-test-1",
        ) as lock:
            lock.mark_stage_started("01_parent", button_field="_btn")
            active = read_active_run_lock(tmp_path)
            assert active is not None
            assert active["run_id"] == "run-test-1"
            assert active["current_stage"] == "01_parent"

            with pytest.raises(RunAlreadyActiveError) as exc_info:
                acquire_run_lock(tmp_path, stages=["01_parent"], entry_point="ui")
            assert "run-test-1" in str(exc_info.value)
            assert "01_parent" in str(exc_info.value)

            marker_1 = lock.mark_stage_saved("01_parent", rows_ok=3, rows_failed=0)
            assert marker_1["seq"] == 1
            assert read_run_marker_token(tmp_path) is not None
            assert read_run_marker_token(tmp_path)[0] == 1

            active_after = read_active_run_lock(tmp_path)
            assert active_after["finished_stages"] == ["01_parent"]

        # After context exit, lock.json is removed and marker seq advanced to 2.
        assert read_active_run_lock(tmp_path) is None
        assert not (tmp_path / RUN_RUNTIME_DIRNAME / RUN_LOCK_FILENAME).exists()
        assert (tmp_path / RUN_RUNTIME_DIRNAME / RUN_MARKER_FILENAME).is_file()
        assert read_run_marker_token(tmp_path)[0] == 2
        status = read_run_status(tmp_path)
        assert status is not None
        assert status["state"] == "completed"

    def test_stale_dead_pid_lock_is_cleaned_up_automatically(
        self, tmp_path: Path
    ) -> None:
        rt_dir = tmp_path / RUN_RUNTIME_DIRNAME
        rt_dir.mkdir(parents=True)
        lock_file = rt_dir / RUN_LOCK_FILENAME
        # PID 999_999_999 cannot exist on POSIX/Darwin (max PID << 1e8).
        lock_file.write_text(
            json.dumps(
                {
                    "run_id": "dead-run",
                    "pid": 999_999_999,
                    "stages": ["01_parent"],
                    "finished_stages": [],
                }
            ),
            encoding="utf-8",
        )
        assert read_active_run_lock(tmp_path) is None
        assert not lock_file.exists()

        with acquire_run_lock(tmp_path, stages=["01_parent"], run_id="fresh-run"):
            active = read_active_run_lock(tmp_path)
            assert active is not None
            assert active["run_id"] == "fresh-run"

    def test_is_stage_unfinished_distinguishes_finished_vs_unfinished(
        self, tmp_path: Path
    ) -> None:
        p1 = tmp_path / "01_parent" / "_referia.yml"
        p2 = tmp_path / "02_child" / "_referia.yml"
        p1.parent.mkdir(parents=True)
        p2.parent.mkdir(parents=True)
        p1.write_text("title: p1\n", encoding="utf-8")
        p2.write_text("title: p2\n", encoding="utf-8")

        lock_info = {
            "run_id": "run-xyz",
            "pid": 1234,
            "stages": ["01_parent", "02_child"],
            "stage_paths": {"01_parent": str(p1), "02_child": str(p2)},
            "finished_stages": ["01_parent"],
        }
        assert (
            is_stage_unfinished_in_run(
                lock_info, study_root=tmp_path, config_file=p1
            )
            is False
        )
        assert (
            is_stage_unfinished_in_run(
                lock_info, study_root=tmp_path, config_file=p2
            )
            is True
        )


class TestWebServerCacheMarkerAndSaveGuard:
    def _setup_two_stage_root(self, root: Path) -> tuple[Path, Path]:
        s1 = _make_stage_dir(
            root / "01_parent",
            [{"id": "r1", "group": "A", "source_text": "from-parent"}],
        )
        s2 = _make_stage_dir(
            root / "02_child",
            [{"id": "r1", "group": "A", "source_text": "from-child"}],
        )
        return s1, s2

    def test_root_server_rebuilds_cached_reviewer_when_run_marker_advances(
        self, tmp_path: Path
    ) -> None:
        s1, _s2 = self._setup_two_stage_root(tmp_path)
        app = create_app(root=str(tmp_path))
        client = TestClient(app)

        # Warm the page cache for 01_parent before any external run writes output.
        r_before = client.get("/01_parent/")
        assert r_before.status_code == 200
        assert "external-run-value" not in r_before.text
        cached_rev_before = app.state.reviewer_cache[str(s1)][1]

        # Simulate an external `referia run` writing scores.csv WITHOUT touching _referia.yml,
        # then bumping `.referia-run/marker.json`.
        pd.DataFrame(
            [
                {
                    "id": "r1",
                    "copied": "external-run-value",
                    "refresh_copied": False,
                    "notes": "written-by-cli",
                }
            ]
        ).to_csv(s1.parent / "scores.csv", index=False)
        bump_run_marker(tmp_path, run_id="cli-1", stage="01_parent")

        # Next GET /01_parent/ must rebuild the cached WebReviewer and show fresh output!
        r_after = client.get("/01_parent/")
        assert r_after.status_code == 200
        assert "external-run-value" in r_after.text
        cached_rev_after = app.state.reviewer_cache[str(s1)][1]
        assert cached_rev_after is not cached_rev_before

    def test_root_save_refuses_unfinished_stage_and_allows_finished_stage(
        self, tmp_path: Path
    ) -> None:
        s1, s2 = self._setup_two_stage_root(tmp_path)
        app = create_app(root=str(tmp_path))
        client = TestClient(app)

        # Warm both stages into reviewer_cache before the run starts.
        assert client.get("/01_parent/").status_code == 200
        assert client.get("/02_child/").status_code == 200

        with acquire_run_lock(
            tmp_path,
            stages=["01_parent", "02_child"],
            stage_paths={"01_parent": s1, "02_child": s2},
            run_id="run-live-77",
        ) as lock:
            # Stage 02_child has NOT finished -> Save is refused with status-warning!
            resp_refused = client.post("/02_child/save")
            assert resp_refused.status_code == 200
            assert "status-warning" in resp_refused.text
            assert "run-live-77" in resp_refused.text
            assert not (s2.parent / "scores.csv").exists()

            # Simulate run finishing 01_parent on disk and marking it saved.
            pd.DataFrame(
                [
                    {
                        "id": "r1",
                        "copied": "stage-1-done",
                        "refresh_copied": False,
                        "notes": "cli-note",
                    }
                ]
            ).to_csv(s1.parent / "scores.csv", index=False)
            lock.mark_stage_saved("01_parent", rows_ok=1)
            lock.mark_stage_started("02_child")

            # While 02_child is STILL running, 01_parent IS finished:
            # 1) Save on 01_parent succeeds (rebuilding from fresh disk output so cli-note survives)
            resp_allowed = client.post("/01_parent/save")
            assert resp_allowed.status_code == 200
            assert "status-ok" in resp_allowed.text
            saved_1 = pd.read_csv(s1.parent / "scores.csv").set_index("id")
            assert saved_1.loc["r1", "copied"] == "stage-1-done"
            assert saved_1.loc["r1", "notes"] == "cli-note"

            # 2) Save on 02_child is STILL refused!
            resp_still_refused = client.post("/02_child/save")
            assert "status-warning" in resp_still_refused.text

        # Once the run releases the lock, Save on 02_child works again.
        resp_after = client.post("/02_child/save")
        assert resp_after.status_code == 200
        assert "status-ok" in resp_after.text

    def test_single_config_save_guard_and_marker_reload(
        self, tmp_path: Path
    ) -> None:
        s1 = _make_stage_dir(
            tmp_path / "single_stage",
            [{"id": "r1", "group": "A", "source_text": "hello"}],
        )
        app = create_app(user_file="_referia.yml", directory=str(s1.parent))
        with TestClient(app) as client:
            assert client.get("/").status_code == 200

            with acquire_run_lock(
                s1.parent,
                stages=["single_stage"],
                stage_paths={"single_stage": s1},
                run_id="run-single-9",
            ):
                refused = client.post("/save")
                assert refused.status_code == 200
                assert "status-warning" in refused.text
                assert "run-single-9" in refused.text

            # External write + marker bump reloads single-config reviewer on next request.
            pd.DataFrame(
                [
                    {
                        "id": "r1",
                        "copied": "reloaded-single",
                        "refresh_copied": False,
                        "notes": "",
                    }
                ]
            ).to_csv(s1.parent / "scores.csv", index=False)
            bump_run_marker(s1.parent, run_id="run-single-9", stage="single_stage")

            page = client.get("/")
            assert page.status_code == 200
            assert "reloaded-single" in page.text
