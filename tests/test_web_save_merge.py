"""Save in ``referia serve`` merges edits made to the store files elsewhere.

Bug 2026-12-18_web-save-overwrites-external-edits: the web reviewer kept
the whole frame in memory and Save wrote it back, reverting cells changed
on disk since load.  Save now reloads changed stores and re-applies only the
cells edited in the session.
"""

import os
import textwrap
import time
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest

from referia.assess import store_merge
from referia.assess.web_review import WebReviewer
from referia.web import routes

# What a page showing one record sends with every post (CIP-0035).
_PANEL = {"index": "a", "_referia_scope": "panel"}


def _write_review(root: Path, output_csv: str) -> Path:
    (root / "input.csv").write_text("Name,title\na,Alpha\nb,Beta\nc,Gamma\n", encoding="utf-8")
    (root / "output.csv").write_text(output_csv, encoding="utf-8")
    (root / "_referia.yml").write_text(
        textwrap.dedent(
            """\
            input:
              type: csv
              filename: input.csv
              index: Name
            output:
              type: csv
              filename: output.csv
              index: Name
              columns:
                - score
                - comment
            review:
              - type: Text
                field: comment
            """
        ),
        encoding="utf-8",
    )
    return root


def _external_edit(path: Path, index: str, column: str, value) -> None:
    """Edit one cell of *path* as another tool would, bumping its mtime."""
    frame = pd.read_csv(path, index_col=0)
    frame.at[index, column] = value
    stat = path.stat()
    frame.to_csv(path)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


def _read_output(root: Path) -> pd.DataFrame:
    return pd.read_csv(root / "output.csv", index_col=0)


@pytest.fixture
def review(tmp_path):
    return _write_review(
        tmp_path,
        "Name,score,comment\na,1,first\nb,2,second\nc,3,third\n",
    )


def _reviewer(root: Path) -> WebReviewer:
    return WebReviewer("_referia.yml", str(root))


class TestSaveMerge:
    def test_unchanged_file_saves_without_merge(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "edited")
        report = reviewer.save_flows()
        assert report == {"merged": False, "conflicts": []}
        assert _read_output(review).at["a", "comment"] == "edited"

    def test_external_edit_to_other_cell_survives_save(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "web edit")
        _external_edit(review / "output.csv", "b", "comment", "edited elsewhere")

        report = reviewer.save_flows()

        assert report["merged"] is True
        assert report["conflicts"] == []
        saved = _read_output(review)
        assert saved.at["a", "comment"] == "web edit"
        assert saved.at["b", "comment"] == "edited elsewhere"
        assert saved.at["c", "comment"] == "third"
        # The reviewer now holds the merged data and keeps its focus.
        assert reviewer._data.get_index() == "a"
        reviewer.set_index("b")
        assert reviewer.get_value("comment") == "edited elsewhere"

    def test_external_edit_to_untouched_column_of_edited_row_survives(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "web edit")
        _external_edit(review / "output.csv", "a", "score", 9)

        reviewer.save_flows()

        saved = _read_output(review)
        assert saved.at["a", "comment"] == "web edit"
        assert saved.at["a", "score"] == 9

    def test_same_cell_conflict_keeps_reviewer_value_and_reports(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "web edit")
        _external_edit(review / "output.csv", "a", "comment", "disk edit")

        report = reviewer.save_flows()

        assert report["merged"] is True
        assert report["conflicts"] == ["a / comment"]
        assert _read_output(review).at["a", "comment"] == "web edit"

    def test_same_value_on_both_sides_is_not_a_conflict(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "agreed")
        _external_edit(review / "output.csv", "a", "comment", "agreed")

        assert reviewer.save_flows()["conflicts"] == []

    def test_edit_to_row_removed_on_disk_is_reported(self, review):
        reviewer = _reviewer(review)
        reviewer.set_index("c")
        reviewer.set_value("comment", "web edit")
        reviewer.set_index("a")
        (review / "input.csv").write_text("Name,title\na,Alpha\nb,Beta\n", encoding="utf-8")
        _external_edit(review / "output.csv", "b", "comment", "x")
        frame = _read_output(review).drop(index="c")
        frame.to_csv(review / "output.csv")

        report = reviewer.save_flows()

        assert "c / comment (no longer in the data; not saved)" in report["conflicts"]

    def test_second_save_after_merge_does_not_merge_again(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "web edit")
        _external_edit(review / "output.csv", "b", "comment", "elsewhere")
        reviewer.save_flows()

        reviewer.set_value("comment", "second edit")
        assert reviewer.save_flows()["merged"] is False
        assert _read_output(review).at["b", "comment"] == "elsewhere"

    def test_touch_without_content_change_is_not_a_change(self, review):
        reviewer = _reviewer(review)
        path = review / "output.csv"
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        assert reviewer._changed_store_files() == []


class _FakeData:
    """Minimal partition-holding stand-in for the merge branches CSV reviews don't reach."""

    def __init__(self, parts, series=()):
        self._d = {k: v.copy() for k, v in parts.items()}
        self._series = set(series)
        self.types = {"input": [], "cache": []}
        self.index = pd.Index(["a", "b"])
        self.columns = pd.Index(["score"])
        self._column = None
        self.cells = {}

    def writable_store_types(self):
        return list(self._d)

    def store_partition(self, typ):
        return self._d[typ]

    def is_series_store(self, typ):
        return typ in self._series

    def replace_store_partition(self, typ, partition):
        self._d[typ] = partition

    def set_column(self, column):
        if column not in self._d["parameters"].index:
            raise KeyError(column)
        self._column = column

    def set_value(self, value):
        self._d["parameters"][self._column] = value

    def set_cell(self, index, column, value):
        if value == "immutable":
            raise KeyError(column)
        self.cells[(index, column)] = value


def _merge_with(monkeypatch, old_parts, fresh_parts, snapshot, series=()):
    reviewer = WebReviewer.__new__(WebReviewer)
    reviewer._data = _FakeData(old_parts, series)
    reviewer._store_snapshot = snapshot
    fresh = _FakeData(fresh_parts, series)

    def fake_load(reload=False):
        reviewer._data = fresh

    monkeypatch.setattr(reviewer, "load_flows", fake_load)
    return reviewer._merge_external_changes(), fresh


class TestMergeBranches:
    def test_parameter_keys_merge_and_conflict(self, monkeypatch):
        old = pd.Series({"x": 1, "y": 2, "z": 3}, dtype=object)
        now = pd.Series({"x": 10, "y": 20, "z": 3, "gone": 5}, dtype=object)
        disk = pd.Series({"x": 1, "y": 99, "z": 30}, dtype=object)
        report, fresh = _merge_with(
            monkeypatch, {"parameters": now}, {"parameters": disk}, {"parameters": old}
        )
        params = fresh.store_partition("parameters")
        assert params["x"] == 10 and params["y"] == 20 and params["z"] == 30
        assert report["conflicts"] == ["y", "gone (no longer in the data; not saved)"]

    def test_series_store_replaced_wholesale(self, monkeypatch):
        old = pd.DataFrame({"v": [1, 2]}, index=["a", "a"])
        now = pd.DataFrame({"v": [1, 5]}, index=["a", "a"])
        disk = pd.DataFrame({"v": [7, 2]}, index=["a", "a"])
        report, fresh = _merge_with(
            monkeypatch, {"series": now}, {"series": disk}, {"series": old}, series={"series"}
        )
        assert fresh.store_partition("series")["v"].tolist() == [1, 5]
        assert report["conflicts"] == ["all of 'series' (edited in both places; this session's copy kept)"]

    def test_unedited_series_store_keeps_disk(self, monkeypatch):
        old = pd.DataFrame({"v": [1, 2]}, index=["a", "a"])
        disk = pd.DataFrame({"v": [7, 2]}, index=["a", "a"])
        report, fresh = _merge_with(
            monkeypatch, {"series": old}, {"series": disk}, {"series": old}, series={"series"}
        )
        assert fresh.store_partition("series")["v"].tolist() == [7, 2]
        assert report["conflicts"] == []

    def test_unwritable_cell_and_dropped_store(self, monkeypatch):
        old = pd.DataFrame({"score": [1, 2]}, index=["a", "b"])
        now = pd.DataFrame({"score": ["immutable", 2]}, index=["a", "b"])
        report, fresh = _merge_with(
            monkeypatch,
            {"output": now, "cache": now},
            {"output": old},
            {"output": old},
        )
        assert report["conflicts"] == ["a / score (could not be written; not saved)"]


class TestDataHooks:
    def test_set_cell_restores_focus(self, review):
        reviewer = _reviewer(review)
        data = reviewer._data
        data.set_column("comment")
        data.set_cell("b", "score", 42)
        assert data.get_index() == "a" and data.get_column() == "comment"
        assert data.store_partition("output").at["b", "score"] == 42
        data._column = "no_such_column"
        data.set_cell("c", "score", 7)
        assert data.get_index() == "a"
        assert data.is_series_store("output") is False

    def test_replace_store_partition(self, review):
        data = _reviewer(review)._data
        replacement = data.store_partition("output").copy()
        data.replace_store_partition("output", replacement)
        assert data.store_partition("output") is replacement

    def test_cache_save_keeps_output_edits_unsaved(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "unsaved")
        reviewer.save_cache_flows()
        assert reviewer.has_unsaved_changes() is True

    def test_a_change_keeps_when_the_value_was_created(self, review):
        for text in ("first edit", "second edit"):
            reviewer = _reviewer(review)
            reviewer.set_value("comment", text)
            reviewer.save_flows()
            row = _read_output(review).loc["a"]
            if text == "first edit":
                created = row["comment_created"]
                assert created == row["comment_modified"]
        assert row["comment_created"] == created
        assert row["comment_modified"] > created

    def test_mark_persisted_without_data_is_noop(self):
        reviewer = WebReviewer.__new__(WebReviewer)
        reviewer._mark_persisted()
        assert not hasattr(reviewer, "_store_snapshot")


class TestRefreshIfStale:
    def test_reloads_when_disk_changed_and_nothing_unsaved(self, review):
        reviewer = _reviewer(review)
        _external_edit(review / "output.csv", "a", "comment", "disk edit")

        assert reviewer.refresh_if_stale() is True
        assert reviewer.get_value("comment") == "disk edit"
        assert reviewer.refresh_if_stale() is False

    def test_keeps_unsaved_edits(self, review):
        reviewer = _reviewer(review)
        reviewer.set_value("comment", "unsaved")
        _external_edit(review / "output.csv", "b", "comment", "disk edit")

        assert reviewer.has_unsaved_changes() is True
        assert reviewer.refresh_if_stale() is False
        assert reviewer.get_value("comment") == "unsaved"

    def test_keeps_pending_row_records(self, review):
        reviewer = _reviewer(review)
        reviewer._pending_row_records = [{"row": "a"}]
        _external_edit(review / "output.csv", "b", "comment", "disk edit")
        assert reviewer.refresh_if_stale() is False

    def test_no_stamps_means_no_change(self):
        reviewer = WebReviewer.__new__(WebReviewer)
        assert reviewer._changed_store_files() == []
        assert reviewer.has_unsaved_changes() is False
        assert reviewer.refresh_if_stale() is False


class TestCachedReviewerRefresh:
    def test_cache_hit_skips_refresh_by_default(self, tmp_path):
        cfg = tmp_path / "_referia.yml"
        cfg.write_text("title: test")
        state = MagicMock()
        cached = MagicMock()
        state.reviewer_cache = {str(cfg): (cfg.stat().st_mtime, cached)}
        assert routes._get_cached_reviewer(state, cfg, "_referia.yml") is cached
        cached.refresh_if_stale.assert_not_called()

    def test_cache_hit_refreshes_stale_reviewer_when_requested(self, tmp_path):
        cfg = tmp_path / "_referia.yml"
        cfg.write_text("title: test")
        state = MagicMock()
        cached = MagicMock()
        state.reviewer_cache = {str(cfg): (cfg.stat().st_mtime, cached)}
        assert (
            routes._get_cached_reviewer(
                state, cfg, "_referia.yml", refresh_stale=True
            )
            is cached
        )
        cached.refresh_if_stale.assert_called_once_with()


class TestStoreMergeHelpers:
    def test_store_paths_skips_unreadable_interface(self, tmp_path):
        class Broken:
            def __contains__(self, key):
                return True

            def __getitem__(self, key):
                raise ValueError(key)

        assert store_merge.store_paths(Broken(), ["output"], tmp_path) == {}

    def test_file_stamp_missing_and_present(self, tmp_path):
        path = tmp_path / "f.csv"
        assert store_merge.file_stamp(path) is None
        path.write_text("x", encoding="utf-8")
        stamp = store_merge.file_stamp(path)
        assert stamp[1] == 1 and len(stamp[2]) == 64

    def test_file_stamp_directory_has_no_hash(self, tmp_path):
        assert store_merge.file_stamp(tmp_path)[2] is None

    def test_stamp_changed_cases(self, tmp_path):
        path = tmp_path / "f.csv"
        assert store_merge.stamp_changed(path, None) is False
        path.write_text("x", encoding="utf-8")
        assert store_merge.stamp_changed(path, None) is True
        stamp = store_merge.file_stamp(path)
        assert store_merge.stamp_changed(path, stamp) is False
        path.write_text("yy", encoding="utf-8")
        assert store_merge.stamp_changed(path, stamp) is True
        path.unlink()
        assert store_merge.stamp_changed(path, stamp) is True

    def test_stamp_changed_directory_compares_mtime(self, tmp_path):
        stamp = store_merge.file_stamp(tmp_path)
        os.utime(tmp_path, ns=(stamp[0], stamp[0] + 5_000_000_000))
        assert store_merge.stamp_changed(tmp_path, stamp) is True

    def test_stamp_changed_unreadable_after_stat(self, tmp_path, monkeypatch):
        path = tmp_path / "f.csv"
        path.write_text("x", encoding="utf-8")
        stamp = (0, 0, "old")
        monkeypatch.setattr(store_merge, "file_stamp", lambda p: None)
        assert store_merge.stamp_changed(path, stamp) is True

    @pytest.mark.parametrize(
        "a, b, expected",
        [
            (float("nan"), None, True),
            (float("nan"), 1, False),
            (1, 1.0, True),
            ("x", "y", False),
            ([1, 2], [1, 2], True),
            ([1, 2], [1, 3], False),
            ([1, 2], [1, 2, 3], False),
            ({"k": 1}, {"k": 1}, True),
        ],
    )
    def test_cells_equal(self, a, b, expected):
        assert store_merge.cells_equal(a, b) is expected

    def test_cells_equal_when_comparison_raises(self):
        class Bad:
            def __eq__(self, other):
                raise ValueError("no")

        assert store_merge.cells_equal(Bad(), Bad()) is False

    def test_cells_equal_when_result_not_reducible(self):
        class Unbool:
            def __bool__(self):
                raise ValueError("ambiguous")

        class Odd:
            def __eq__(self, other):
                return Unbool()

        assert store_merge.cells_equal(Odd(), Odd()) is False

    def test_is_na_unhashable_scalar_like(self):
        assert store_merge._is_na(pd.NA) is True
        assert store_merge._is_na([1]) is False

    def test_changed_keys_and_cells(self):
        old = pd.Series({"x": 1, "y": 2})
        now = pd.Series({"x": 1, "y": 3, "z": 4})
        assert store_merge.changed_keys(now, old) == ["y", "z"]
        assert store_merge.changed_keys(now, None) == ["x", "y", "z"]
        old_df = pd.DataFrame({"s": [1, 2]}, index=["a", "b"])
        now_df = pd.DataFrame({"s": [1, 5], "t": [None, "n"]}, index=["a", "b"])
        assert list(store_merge.changed_cells(now_df, old_df)) == [("b", "s"), ("b", "t")]

    def test_partition_changed(self):
        df = pd.DataFrame({"s": [1, 2]}, index=["a", "a"])
        assert store_merge.partition_changed(df, None) is True
        assert store_merge.partition_changed(df.iloc[:0], None) is False
        assert store_merge.partition_changed(df, df.copy()) is False
        assert store_merge.partition_changed(df, df.iloc[:1]) is True
        assert store_merge.partition_changed(df, df.set_axis(["a", "b"])) is True
        assert store_merge.partition_changed(df, df.rename(columns={"s": "t"})) is True
        assert store_merge.partition_changed(df, pd.Series([1, 2], index=["a", "a"])) is True
        assert store_merge.partition_changed(df, df.astype(float)) is False
        changed = df.copy()
        changed.iloc[1, 0] = 7
        assert store_merge.partition_changed(df, changed) is True

    def test_store_paths(self, tmp_path):
        interface = {
            "input": {
                "type": "hstack",
                "specifications": [
                    {"filename": "a.csv"},
                    {"filename": "b.csv", "directory": "sub"},
                ],
            },
            "output": {"filename": "/abs/out.csv"},
            "cache": {"type": "local"},
            "parameters": "not a dict",
        }
        paths = store_merge.store_paths(interface, ["input", "output", "cache", "parameters", "absent"], tmp_path)
        assert paths == {
            "input": [tmp_path / "a.csv", tmp_path / "sub" / "b.csv"],
            "output": [Path("/abs/out.csv")],
        }


class TestSaveRoute:
    def test_plain_status(self):
        assert routes._save_status_html(None) == '<span class="status-ok">&#10003; Saved</span>'
        assert routes._save_status_html({"merged": False}) == '<span class="status-ok">&#10003; Saved</span>'

    def test_merged_without_conflicts(self):
        html = routes._save_status_html({"merged": True, "conflicts": []})
        assert "status-ok" in html and "merged" in html

    def test_conflicts_are_listed_and_escaped(self):
        conflicts = [f"r{i} / <c>" for i in range(7)]
        html = routes._save_status_html({"merged": True, "conflicts": conflicts})
        assert "status-warning" in html
        assert "r0 / &lt;c&gt;" in html
        assert "r5" not in html and "and 2 more" in html

    def test_refresh_stale_reviewer_tolerates_errors(self, caplog):
        reviewer = MagicMock()
        reviewer.refresh_if_stale.side_effect = RuntimeError("boom")
        routes._refresh_stale_reviewer(reviewer)
        assert "changed on disk" in caplog.text
        routes._refresh_stale_reviewer(object())

    def test_save_route_reports_merge(self, review):
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        app = create_app("_referia.yml", str(review))
        with TestClient(app) as client:
            reviewer = app.state.reviewer
            reviewer.set_value("comment", "web edit")
            _external_edit(review / "output.csv", "a", "comment", "disk edit")
            response = client.post("/save")

        assert response.status_code == 200
        assert "a / comment" in response.text
        assert _read_output(review).at["a", "comment"] == "web edit"

    def test_record_request_shows_external_edit(self, review):
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        app = create_app("_referia.yml", str(review))
        with TestClient(app) as client:
            _external_edit(review / "output.csv", "a", "comment", "disk edit")
            client.get("/")
            assert app.state.reviewer.get_value("comment") == "disk edit"
            _external_edit(review / "output.csv", "b", "comment", "record disk edit")
            resp = client.get("/record", params={"index": "b"})
            assert resp.status_code == 200
            assert "record disk edit" in resp.text

    def test_field_post_after_disk_edit_still_reports_merge(self, review):
        """Regression: POST /field/... must not silently reload disk before Save."""
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        app = create_app("_referia.yml", str(review))
        with TestClient(app) as client:
            client.get("/")
            _external_edit(review / "output.csv", "b", "comment", "disk edit")
            upd = client.post("/field/comment", data={"comment": "web edit", **_PANEL})
            assert upd.status_code == 200
            save_resp = client.post("/save")

        assert save_resp.status_code == 200
        assert "merged with changes made to the files outside this page" in save_resp.text
        out = _read_output(review)
        assert out.at["a", "comment"] == "web edit"
        assert out.at["b", "comment"] == "disk edit"

    def test_field_post_after_same_cell_disk_edit_warns_conflict(self, review):
        """Regression: editing an open form after a same-cell disk edit warns on Save."""
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        app = create_app("_referia.yml", str(review))
        with TestClient(app) as client:
            client.get("/")
            _external_edit(review / "output.csv", "a", "comment", "disk edit")
            client.post("/field/comment", data={"comment": "web edit", **_PANEL})
            save_resp = client.post("/save")

        assert save_resp.status_code == 200
        assert "status-warning" in save_resp.text
        assert "a / comment" in save_resp.text
        assert _read_output(review).at["a", "comment"] == "web edit"

    def test_root_mode_field_post_preserves_merge_and_view_refreshes(self, tmp_path):
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        sub = _write_review(
            tmp_path / "rev" if not (tmp_path / "rev").mkdir() else tmp_path / "rev",
            "Name,score,comment\na,1,first\nb,2,second\nc,3,third\n",
        )
        app = create_app(root=str(tmp_path))
        with TestClient(app) as client:
            client.get("/rev/")
            _external_edit(sub / "output.csv", "a", "comment", "disk edit")
            client.post("/rev/field/comment", data={"comment": "web edit", **_PANEL})
            save_resp = client.post("/rev/save")
            assert "status-warning" in save_resp.text
            assert "a / comment" in save_resp.text

            _external_edit(sub / "output.csv", "b", "comment", "fresh on disk")
            rec_resp = client.get("/rev/record", params={"index": "b"})
            assert "fresh on disk" in rec_resp.text

            _external_edit(sub / "output.csv", "b", "comment", "index disk")
            idx_resp = client.get("/rev/")
            assert "index disk" in idx_resp.text

    def test_root_hub_and_permalink_hub_forward_refresh_flag(self, review, tmp_path):
        from fastapi.testclient import TestClient
        from referia.web.app import create_app

        # Path-mode hub (config at serve root)
        app = create_app(root=str(review))
        with TestClient(app) as client:
            client.get("/")
            _external_edit(review / "output.csv", "b", "comment", "hub disk")
            client.post("/field/comment", data={"comment": "hub web", **_PANEL})
            save_resp = client.post("/save")
            assert "merged with changes made" in save_resp.text
            _external_edit(review / "output.csv", "b", "comment", "hub record")
            assert "hub record" in client.get("/record", params={"index": "b"}).text

        # Permalink-mode hub (permalink: /)
        perm_root = tmp_path / "perm"
        perm_root.mkdir()
        _write_review(perm_root, "Name,score,comment\na,1,first\nb,2,second\n")
        yml_body = (perm_root / "_referia.yml").read_text(encoding="utf-8")
        (perm_root / "_referia.yml").unlink()
        (perm_root / "hub.md").write_text(
            f"---\nreferia_config_version: 2\nlayout: referia\npermalink: /\n{yml_body}---\n",
            encoding="utf-8",
        )
        perm_app = create_app(root=str(perm_root), urls="permalink")
        with TestClient(perm_app) as client:
            client.get("/")
            _external_edit(perm_root / "output.csv", "b", "comment", "perm disk")
            client.post("/field/comment", data={"comment": "perm web", **_PANEL})
            assert "merged with changes made" in client.post("/save").text
            _external_edit(perm_root / "output.csv", "b", "comment", "perm record")
            assert "perm record" in client.get("/record", params={"index": "b"}).text
