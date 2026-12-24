"""Tests for CIP-0030 Part 1: ``referia provenance`` and mixed settings in store status."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from referia.assess.compute.stores import named_store_status
from referia.assess.pipeline_run import execute_run, plan_run
from referia.assess.provenance import (
    FieldProvenance,
    ProvenanceError,
    SettingsGroup,
    field_provenance,
    find_stage_records,
    format_index_records,
    format_provenance,
    index_records,
    mixed_settings,
    mixed_settings_status,
    stage_provenance,
)
from referia.assess.row_records import RowRecord, read_stage_records, write_stage_records
from referia.cli import main as cli_main

from test_cip002d_pipeline_run import _make_study


def _rec(index, *, function="f", fields="out", settings=None, data_args="", run_id="r1",
         finished="2026-12-24T10:00:00Z", version="1", model_version="unknown", prompt_hash=""):
    return RowRecord(
        index=index, function=function, version=version, fields=fields,
        settings=json.dumps(settings or {}, sort_keys=True), prompt_hash=prompt_hash,
        finished=finished, reply_source="none", model_version=model_version,
        data_args=data_args,
    )


def _frame(records, run_id="r1"):
    from dataclasses import asdict

    return pd.DataFrame([{**asdict(r), "run_id": run_id} for r in records])


def _set_template(stage: Path, template: str) -> None:
    text = stage.read_text(encoding="utf-8")
    stage.write_text(text.replace("'{{ x }}-c'", f"'{template}'"), encoding="utf-8")


def _blank_row(store: Path, index: str, column: str) -> None:
    df = pd.read_csv(store)
    df.loc[df["id"] == index, column] = None
    df.to_csv(store, index=False)


@pytest.fixture
def changed_study(tmp_path):
    """``01_copy`` run for both rows, then its template changed and one row run again."""
    root = _make_study(tmp_path / "study")
    assert execute_run(plan_run(root), run_id="r-1").state == "completed"
    _set_template(root / "01_copy.md", "{{ x }}-d")
    _blank_row(root / "a.csv", "r2", "copied")
    assert execute_run(plan_run(root, only="01_copy"), run_id="r-2").state == "completed"
    return root


# ---------------------------------------------------------------------------
# Counting settings combinations
# ---------------------------------------------------------------------------

def test_settings_change_and_one_row_run_reports_both(changed_study):
    df = pd.read_csv(changed_study / "a.csv")
    assert df.set_index("id")["copied"].to_dict() == {"r1": "a-c", "r2": "b-d"}
    (result,) = stage_provenance(changed_study, "01_copy", ["copied"])
    assert result.unknown == 0
    assert result.rows == 2
    assert sorted((g.rows, g.settings["template"]) for g in result.groups) == [
        (1, "{{ x }}-c"),
        (1, "{{ x }}-d"),
    ]
    # The row argument differs by row and is not part of a combination.
    assert all("x" not in g.settings for g in result.groups)


def test_rows_without_records_are_unknown(changed_study):
    store = changed_study / "a.csv"
    df = pd.read_csv(store)
    df = pd.concat([df, pd.DataFrame([{"id": "old", "src": "z", "copied": "z-old"}])])
    df.to_csv(store, index=False)
    (result,) = stage_provenance(changed_study, "01_copy", ["copied"])
    assert result.unknown == 1
    assert result.rows == 3
    assert result.n_combinations == 3
    text = format_provenance([result])
    assert "copied: 3 rows" in text
    assert "1  unknown (made before run records)" in text


def test_stage_without_records_reports_unknown_only(tmp_path):
    root = _make_study(tmp_path / "study")
    pd.DataFrame([{"id": "r1", "copied": "x"}, {"id": "r2", "copied": None}]).to_csv(
        root / "a.csv", index=False
    )
    (result,) = stage_provenance(root, "01_copy")
    assert result.field == "copied"
    assert result.groups == [] and result.unknown == 1


def test_default_fields_are_recorded_and_stored(changed_study):
    assert [r.field for r in stage_provenance(changed_study, "02_more")] == ["more"]


def test_default_fields_without_declared_columns_use_the_store(tmp_path):
    root = _make_study(tmp_path / "study")
    stage = root / "01_copy.md"
    stage.write_text(stage.read_text(encoding="utf-8").replace("  columns:\n  - copied\n", ""), encoding="utf-8")
    pd.DataFrame([{"id": "r1", "copied": "x", "extra": 1}]).to_csv(root / "a.csv", index=False)
    assert [r.field for r in stage_provenance(root, "01_copy")] == ["copied", "extra"]


def test_field_with_no_store_is_not_counted():
    records = _frame([_rec("a"), _rec("b")])
    result = field_provenance(records, "out", store=None)
    assert result.unknown is None and result.rows == 2
    assert "rows without records are not counted" in format_provenance([result])


def test_combination_includes_function_version_and_model():
    records = _frame([
        _rec("a", settings={"temperature": 0}, model_version="gpt-4o"),
        _rec("b", settings={"temperature": 0}, model_version="gpt-4o"),
        _rec("c", settings={"temperature": 0}, model_version="gpt-4o-mini"),
        _rec("d", settings={"temperature": 0}, version="2"),
    ])
    groups = field_provenance(records, "out").groups
    assert [g.rows for g in groups] == [2, 1, 1]


def test_old_records_without_data_args_drop_settings_that_vary_within_a_run():
    records = _frame([
        _rec("a", settings={"temperature": 0, "text": "sha256:aaa"}),
        _rec("b", settings={"temperature": 0, "text": "sha256:bbb"}),
    ]).drop(columns=["data_args"])
    (group,) = field_provenance(records, "out").groups
    assert group.rows == 2 and group.settings == {"temperature": 0}


def test_recorded_data_args_are_dropped():
    records = _frame([
        _rec("a", settings={"t": 1, "text": "sha256:aaa"}, data_args="text"),
        _rec("b", settings={"t": 1, "text": "sha256:bbb"}, data_args="text"),
    ])
    (group,) = field_provenance(records, "out").groups
    assert group.settings == {"t": 1}


def test_multi_field_records_count_for_each_field():
    records = _frame([_rec("a", fields="x, y"), _rec("b", fields="y")])
    assert field_provenance(records, "x").rows == 1
    assert field_provenance(records, "y").rows == 2


def test_bad_settings_text_counts_as_empty():
    records = _frame([_rec("a")])
    records.loc[0, "settings"] = "not json"
    records = pd.concat([records, _frame([_rec("b")])], ignore_index=True)
    records.loc[1, "settings"] = "[1, 2]"
    (group,) = field_provenance(records, "out").groups
    assert group.settings == {} and group.rows == 2


def test_label_and_dict():
    group = SettingsGroup(
        function="llm", version="1.2", model_version="gpt-4o-mini", prompt_hash="sha256:" + "a" * 64,
        settings={"temperature": 0, "prompt_variant": "A_current"}, rows=3,
        first="2026-12-23T10:00:00Z", last="2026-12-24T10:00:00Z",
    )
    label = group.label()
    assert label.startswith("llm 1.2, gpt-4o-mini, prompt_variant A_current, temperature 0")
    assert "prompt sha256:aaaaaaaa" in label
    assert label.endswith("2026-12-23 to 2026-12-24")
    same_day = SettingsGroup("f", "unknown", "unknown", "", {}, 1, "2026-12-24T01:00:00Z", "2026-12-24T02:00:00Z")
    assert same_day.label() == "f, 2026-12-24"
    assert group.to_dict()["rows"] == 3
    assert FieldProvenance("out", [group], 2).to_dict()["rows"] == 5


# ---------------------------------------------------------------------------
# One row's records
# ---------------------------------------------------------------------------

def test_index_records_show_latest_settings(changed_study):
    (rec,) = index_records(changed_study, "01_copy", "r2")
    assert rec["run_id"] == "r-2"
    assert rec["settings"]["template"] == "{{ x }}-d"
    assert index_records(changed_study, "01_copy", "r2", field="nothing") == []
    assert index_records(changed_study, "01_copy", "missing") == []
    text = format_index_records("r2", [rec])
    assert "r2 / copied:" in text and "settings.template: {{ x }}-d" in text


def test_index_records_without_records_file(tmp_path):
    root = _make_study(tmp_path / "study")
    assert index_records(root, "01_copy", "r1") == []
    assert "no records" in format_index_records("r1", [])


def test_unknown_stage_and_non_referia_file(tmp_path):
    root = _make_study(tmp_path / "study")
    with pytest.raises(ProvenanceError, match="no stage"):
        stage_provenance(root, "nope")
    (root / "notes.md").write_text("---\nlayout: page\n---\n", encoding="utf-8")
    with pytest.raises(ProvenanceError, match="not a referia stage"):
        stage_provenance(root, "notes")
    (root / "broken.md").write_text("---\n: [\n---\n", encoding="utf-8")
    with pytest.raises(ProvenanceError, match="could not read"):
        index_records(root, "broken", "r1")


def test_unreadable_output_store_is_skipped(tmp_path):
    root = _make_study(tmp_path / "study")
    (root / "a.csv").mkdir()
    (result,) = stage_provenance(root, "01_copy")
    assert result.field == "copied" or result.unknown is None


# ---------------------------------------------------------------------------
# Mixed settings in store status
# ---------------------------------------------------------------------------

def test_mixed_settings_counts_unknown_rows_with_data():
    records = _frame([_rec("a", settings={"t": 1}), _rec("b", settings={"t": 1})])
    assert mixed_settings(records) == {}
    data = pd.DataFrame({"out": ["x", "y", "z"]}, index=["a", "b", "c"])
    assert mixed_settings(records, data) == {"out": 2}
    assert mixed_settings(None) == {}


def test_find_stage_records_looks_in_parents(tmp_path):
    root = tmp_path / "study"
    (root / "reviews").mkdir(parents=True)
    write_stage_records(root, "reviews/embed", [_rec("a")], "r1")
    found = find_stage_records(root / "reviews" / "embed.md")
    assert list(found["index"]) == ["a"]
    assert find_stage_records(root / "reviews" / "other.md") is None


def test_store_status_flags_mixed_settings(changed_study):
    iface = SimpleNamespace(directory=str(changed_study), user_file="01_copy.md")
    entry = mixed_settings_status(changed_study / "01_copy.md")
    assert entry["columns"] == {"copied": 2}
    status = named_store_status(iface)
    assert status["mixed_settings"]["columns"] == {"copied": 2}
    assert "referia provenance" in status["mixed_settings"]["label"]


def test_store_status_without_records_or_config(tmp_path):
    root = _make_study(tmp_path / "study")
    iface = SimpleNamespace(directory=str(root), user_file="01_copy.md")
    assert "mixed_settings" not in named_store_status(iface)
    assert "mixed_settings" not in named_store_status(SimpleNamespace(directory=str(root), user_file=""))


def test_store_status_record_errors_are_logged(changed_study, monkeypatch, caplog):
    from referia.assess import provenance

    def boom(*_a, **_k):
        raise RuntimeError("bad parquet")

    monkeypatch.setattr(provenance, "find_stage_records", boom)
    iface = SimpleNamespace(directory=str(changed_study), user_file="01_copy.md")
    assert "mixed_settings" not in named_store_status(iface)
    assert "bad parquet" in caplog.text


class _FakeCustomFrame:
    def __init__(self, df):
        self._df = df
        self.columns = df.columns

    def to_pandas(self):
        return self._df


def test_mixed_settings_status_reads_custom_frames(tmp_path):
    root = tmp_path / "study"
    root.mkdir()
    write_stage_records(root, "s", [_rec("a")], "r1")
    data = _FakeCustomFrame(pd.DataFrame({"out": ["x", "y"], "other": [1, 2]}, index=["a", "b"]))
    entry = mixed_settings_status(root / "s.md", data)
    assert entry["columns"] == {"out": 2}
    no_cols = _FakeCustomFrame(pd.DataFrame({"other": [1]}, index=["a"]))
    assert mixed_settings_status(root / "s.md", no_cols) is None
    assert mixed_settings_status(root / "s.md", pd.DataFrame({"out": ["x"]}, index=["a"])) is None


def test_web_reviewer_store_status_shows_mixed_settings(changed_study):
    from referia.assess.web_review import WebReviewer

    stage = changed_study / "01_copy.md"
    text = stage.read_text(encoding="utf-8")
    stage.write_text(
        text.replace(
            "review:",
            "compute:\n- field: store_status\n  function: named_store_status\n  args: {}\nreview:",
            1,
        ),
        encoding="utf-8",
    )
    reviewer = WebReviewer(user_file="01_copy.md", directory=str(changed_study))
    status = reviewer.get_value("store_status")
    assert status["mixed_settings"]["columns"] == {"copied": 2}


class _SyncReviewer:
    """Just enough of a WebReviewer for ``_sync_candidate_store_status``."""

    def __init__(self, used, mixed, status, fail=False):
        self._data = SimpleNamespace(columns=["store_status"], set_value_column=self._set)
        self._used, self._mixed, self._status, self._fail = used, mixed, status, fail
        self.written = None

    def candidates_used(self):
        return self._used

    def _mixed_settings_status(self):
        return self._mixed

    def get_value(self, _field):
        if self._fail:
            raise RuntimeError("no value")
        return self._status

    def _set(self, value, _field):
        self.written = value


def test_store_status_sync_adds_both_entries():
    from referia.assess.web_review import WebReviewer

    sync = WebReviewer._sync_candidate_store_status
    both = _SyncReviewer(["cand"], {"label": "m", "columns": {"c": 2}}, {"old": 1})
    sync(both)
    assert both.written["old"] == 1
    assert both.written["candidates_used"]["names"] == ["cand"]
    assert both.written["mixed_settings"]["columns"] == {"c": 2}

    nothing = _SyncReviewer([], None, {})
    sync(nothing)
    assert nothing.written is None

    failing = _SyncReviewer(["cand"], None, {}, fail=True)
    sync(failing)
    assert failing.written is None

    no_column = _SyncReviewer(["cand"], None, {})
    no_column._data.columns = []
    sync(no_column)
    assert no_column.written is None


def test_field_names_and_settings_tolerate_missing_values():
    from referia.assess.provenance import _load_settings, _split_names, recorded_fields

    assert _split_names(None) == []
    assert _load_settings(None) == {} and _load_settings("") == {}
    assert recorded_fields(None) == []


def test_web_reviewer_mixed_settings_errors_are_logged(monkeypatch, caplog):
    from referia.assess import provenance
    from referia.assess.web_review import WebReviewer

    def boom(*_a, **_k):
        raise RuntimeError("bad records")

    monkeypatch.setattr(provenance, "mixed_settings_status", boom)
    reviewer = WebReviewer.__new__(WebReviewer)
    reviewer._directory = "/tmp"
    reviewer._data = None
    reviewer._interface = SimpleNamespace(user_file="s.md")
    assert reviewer._mixed_settings_status() is None
    assert "bad records" in caplog.text
    reviewer._interface = SimpleNamespace(user_file=None)
    assert reviewer._mixed_settings_status() is None


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def _cli(capsys, *argv):
    with pytest.raises(SystemExit) as exc:
        cli_main(list(argv))
    out = capsys.readouterr()
    return exc.value.code, out.out, out.err


def test_cli_counts(changed_study, capsys):
    code, out, _ = _cli(capsys, "provenance", "--root", str(changed_study), "01_copy", "--field", "copied")
    assert code == 0
    assert out.startswith("copied: 2 rows")
    assert "template {{ x }}-c" in out and "template {{ x }}-d" in out


def test_cli_json_and_index(changed_study, capsys):
    code, out, _ = _cli(capsys, "provenance", "--root", str(changed_study), "01_copy", "--format", "json")
    assert code == 0
    data = json.loads(out)
    assert data["stage"] == "01_copy"
    assert data["fields"][0]["field"] == "copied"

    code, out, _ = _cli(capsys, "provenance", "--root", str(changed_study), "01_copy", "--index", "r1")
    assert code == 0 and "r1 / copied:" in out

    code, out, _ = _cli(
        capsys, "provenance", "--root", str(changed_study), "01_copy", "--index", "r1", "--format", "json"
    )
    assert json.loads(out)["records"][0]["index"] == "r1"


def test_cli_empty_stage_and_errors(tmp_path, capsys):
    root = tmp_path / "study"
    root.mkdir()
    (root / "empty.md").write_text("---\nlayout: referia\n---\n", encoding="utf-8")
    code, out, _ = _cli(capsys, "provenance", "--root", str(root), "empty")
    assert code == 0 and "no records and no stored fields" in out
    code, _, err = _cli(capsys, "provenance", "--root", str(root), "missing")
    assert code == 2 and "no stage" in err
