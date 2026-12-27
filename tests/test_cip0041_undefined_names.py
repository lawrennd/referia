"""Regression tests for names that were undefined when their line ran (CIP-0041)."""

import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd
import pytest

from referia.assess import review
from referia.assess.data import CustomDataFrame
from referia.system import Sys
from referia.util.misc import draft_combinator, mapping
from referia.util.text import word_cloud
from referia.util.widgets import MyFileChooser


def test_draft_helpers_print_camel_case_fields(capsys):
    draft_combinator("summary", ["job title"])
    mapping("summary", ["job title"])

    out = capsys.readouterr().out
    assert "{jobTitle}" in out
    assert out.count("jobTitle: job title") == 2


def test_word_cloud_uses_the_text():
    cloud = word_cloud("penguin penguin walrus", "unused.png")
    assert {"penguin", "walrus"} <= set(cloud.words_)


def test_file_chooser_lists_files_under_path(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.txt").write_text("x", encoding="utf-8")

    widget = MyFileChooser(path=str(tmp_path), directory="docs", glob="*.txt")

    assert widget.options == ("", "a.txt")


def test_extract_file_runs_pdfannots(tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"")
    data = Mock()
    data.get_value_column.return_value = str(pdf)

    with patch.object(subprocess, "run") as run:
        Sys.extract_file(Mock(), {"source": "file", "extractor": "pdfannots"}, data)

    run.assert_called_once_with(["pdfannots", str(pdf)], capture_output=True)


def test_series_without_selector_is_reported():
    frame = SimpleNamespace(interface={"series": {}})
    with pytest.raises(ValueError, match="selector"):
        CustomDataFrame._load_series(frame)


def test_missing_regexp_source_is_named():
    df = pd.DataFrame({"a": ["x"]})
    with pytest.raises(KeyError, match="absent"):
        CustomDataFrame._series_from_regexp_of_field(Mock(), df, "absent", "(x)", "field")


@pytest.mark.parametrize("body", [{"type": "Text"}, [{"type": "Text"}]])
def test_dynamic_cluster_rebuilds_each_loop_element(body):
    details = {"type": "loop", "start": 0, "stop": 3, "body": body}
    reviewer = Mock()
    cluster = review.DynamicWidgetCluster(details=details, name="loop", parent=reviewer)

    with patch.object(review, "extract_review") as extract:
        cluster.from_details()

    built = [call.args[0] for call in extract.call_args_list]
    assert [d["element"] for d in built] == [0, 1, 2]
    assert [d["local"]["element"] for d in built] == [0, 1, 2]
    assert all(call.args[1:] == (reviewer, cluster) for call in extract.call_args_list)
