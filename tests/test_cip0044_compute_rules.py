"""CIP-0044: warnings for computes that are in the wrong place."""

from __future__ import annotations

import json
import logging

import pandas as pd
import pytest
import yaml

from referia.check import format_json, format_text, scan_configs
from referia.config import compute_rules
from referia.config.compute_rules import compute_warnings

FUNCTIONS = {
    "render_liquid": None,
    "today": None,
    "identity": "pure",
    "named_store_status": "read-io",
    "llm_chat": "external",
    "mystery": None,
}


@pytest.fixture(autouse=True)
def input_functions(monkeypatch):
    """An input has only lynguine's own functions unless it sets a profile."""
    own = {"render_liquid": None, "today": None}
    monkeypatch.setattr(compute_rules, "input_effects", lambda: own)


def warn(data, **kwargs):
    return compute_warnings(data, functions=FUNCTIONS, **kwargs)


def pre(**entry):
    entry = {"field": "Note", "function": "render_liquid", **entry}
    return {"review": [{"type": "precompute", "specifications": [entry]}]}


def top(**entry):
    return {"compute": [{"field": "Note", "function": "render_liquid", **entry}]}


# What fits ------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"review": [{"field": "Note", "type": "Textarea"}]},
        {"input": {"compute": {"field": "Label", "function": "render_liquid"}}},
        pre(),
        pre(refresh=False),
        pre(function="identity", row_args={"value": "Name"}),
        pre(subseries_args={"values": "n"}),
        top(memo="inputs"),
        top(refresh=True),
        {
            "review": [
                {
                    "type": "PopulateButton",
                    "args": {"compute": {"field": "Note", "function": "llm_chat", "refresh": True}},
                }
            ]
        },
    ],
)
def test_a_compute_in_the_right_place_gives_no_warning(data):
    assert warn(data) == []


# Rule 1: inputs ---------------------------------------------------------------


@pytest.mark.parametrize("key", ["refresh", "memo"])
def test_an_input_ignores_refresh_and_memo(key):
    data = {"input": {"compute": [{"field": "A", "function": "today", key: False}]}}
    (message,) = warn(data)
    assert message.startswith("input compute: today for A")
    assert f"sets {key}, which an input ignores" in message


def test_an_input_without_a_profile_has_fewer_functions():
    entry = {"field": "A", "function": "identity"}
    (message,) = warn({"input": {"compute": entry}})
    assert "unless it sets compute_profile" in message
    assert warn({"input": {"compute": entry, "compute_profile": "restricted"}}) == []


def test_computes_in_nested_and_older_inputs_are_found():
    entry = {"field": "A", "function": "today", "refresh": True}
    nested = {
        "input": {
            "type": "hstack",
            "specifications": [{"type": "vstack", "specifications": [{"compute": entry}]}],
        }
    }
    assert len(warn(nested)) == 1
    (message,) = warn({"allocation": [{"compute": entry}]})
    assert message.startswith("allocation compute")


# Rule 2: saved stores -----------------------------------------------------------


@pytest.mark.parametrize("key", ["output", "scores", "writeseries", "cache", "parameters"])
def test_a_saved_store_computes_nothing(key):
    data = {key: {"compute": [{"field": "Note", "function": "today", "refresh": False}]}}
    (message,) = warn(data)
    assert message.startswith(f"{key} compute: today for Note")
    assert "typed by hand" in message


# Rule 3: pre-computes -------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "text"),
    [
        ({"refresh": True}, "sets refresh: true"),
        ({"memo": "inputs"}, "sets memo"),
        ({"memo": True}, "sets memo"),
        ({"column_args": {"v": "Score"}}, "reads other records"),
        ({"function": "llm_chat"}, "calls an outside service"),
        ({"function": "mystery"}, "does not declare its effect"),
    ],
)
def test_a_pre_compute_only_fills_in_blanks(entry, text):
    (message,) = warn(pre(**entry))
    assert message.startswith("precompute: ")
    assert text in message


def test_pre_computes_inside_a_section_are_found():
    section = {"review": [{"type": "Section", "entries": pre(refresh=True)["review"]}]}
    assert len(warn(section)) == 1


def test_one_pre_compute_may_be_written_without_a_list():
    data = pre(refresh=True)
    data["review"][0]["specifications"] = data["review"][0]["specifications"][0]
    assert len(warn(data)) == 1


# Rule 5: the top-level compute ------------------------------------------------------


@pytest.mark.parametrize("entry", [{}, {"refresh": False}])
def test_a_top_level_compute_that_only_fills_in_blanks(entry):
    (message,) = warn(top(**entry))
    assert "only fills in blanks" in message


def test_a_listing_may_fill_in_blanks_from_the_top_level():
    assert warn({**top(), "display": {"layout": "inline_list"}}) == []
    assert len(warn({**top(), "display": {"layout": "side_by_side"}})) == 1


@pytest.mark.parametrize("entry", [{}, {"memo": "inputs"}, {"refresh": True}])
@pytest.mark.parametrize("layout", ["side_by_side", "inline_list"])
def test_a_top_level_call_to_an_outside_service_belongs_on_a_button(entry, layout):
    data = {**top(function="llm_chat", **entry), "display": {"layout": layout}}
    (message,) = warn(data)
    assert message.endswith("calls an outside service without being asked. Use a button")


@pytest.mark.parametrize("key", ["review", "scorer"])
def test_a_top_level_compute_should_not_write_what_the_reviewer_edits(key):
    review = [{"type": "Section", "entries": [{"field": "Note", "type": "Textarea"}]}]
    (message,) = warn({**top(refresh=True), key: review})
    assert "replaces what the reviewer enters in Note" in message


def test_a_top_level_compute_may_write_what_is_only_shown():
    assert warn({**top(refresh=True), "review": [{"field": "Note", "type": "HTML"}]}) == []


# Rules 6 to 8 ---------------------------------------------------------------------


def test_a_store_status_pre_compute_should_be_the_setting():
    (message,) = warn(pre(function="named_store_status", refresh=True))
    assert "Use store_status: true" in message


@pytest.mark.parametrize("value", [True, False])
def test_the_store_status_setting_gives_no_warning(value):
    assert warn({"store_status": value, "output": {"columns": ["Name"]}}) == []


@pytest.mark.parametrize("value", ["yes", None, {"field": "status"}])
def test_the_store_status_setting_is_true_or_false(value):
    (message,) = warn({"store_status": value})
    assert message.startswith("store_status: must be true or false")


def test_the_store_status_setting_needs_no_saved_column():
    data = {"store_status": True, "output": {"columns": ["Name", "store_status"]}}
    (message,) = warn(data)
    assert message.startswith("output columns: lists store_status")


@pytest.mark.parametrize(
    "strict, careful", [({}, True), ({"strict_columns": True}, True), ({"strict_columns": False}, False)]
)
def test_the_advice_says_when_a_saved_column_must_stay_listed(strict, careful):
    output = {"columns": ["Name", "store_status"], **strict}
    (message,) = warn({"store_status": True, "output": output})
    assert ("unless the saved file" in message) is careful


def test_post_computes_will_be_removed():
    data = pre()
    data["review"][0]["type"] = "postcompute"
    (message,) = warn(data)
    assert "will be removed" in message


@pytest.mark.parametrize("phase", ["precompute", "postcompute"])
def test_the_other_top_level_phases_are_ignored_by_the_web_reviewer(phase):
    (message,) = warn({phase: [{"field": "A", "function": "today"}]})
    assert message.startswith(f"top-level {phase}: is ignored")


@pytest.mark.parametrize(
    "data",
    [
        {"input": {"compute": {"field": "A", "function": "nope"}}},
        pre(function="nope"),
        top(function="nope", refresh=True),
        {"review": [{"type": "PopulateButton", "compute": {"function": "nope"}}]},
        {"review": [{"type": "PopulateButton", "args": {"compute": {"function": "nope"}}}]},
    ],
)
def test_an_unknown_function_is_reported_in_every_place(data):
    (message,) = warn(data, profile="unrestricted")
    assert "not available here with compute_profile 'unrestricted'" in message


def test_an_entry_without_a_function_is_reported_once():
    (message,) = warn({"compute": [{"field": "A", "type": "python"}]})
    assert "names no function" in message


def test_long_field_lists_are_shortened_and_repeats_dropped():
    data = pre(field=["a", "b", "_", "c", "d"], refresh=True)
    data["review"] *= 2
    (message,) = warn(data)
    assert "for a, b, c, ... sets" in message


@pytest.mark.parametrize("junk", [None, "text", 3, ["text"], {"a": 1}])
def test_malformed_sections_do_not_raise(junk):
    keys = ("input", "output", "review", "compute", "display", "precompute")
    warn(dict.fromkeys(keys, junk))
    warn({"review": [{"type": "precompute", "specifications": junk}], "input": {"compute": junk}})


# referia check and the web reviewer ------------------------------------------------


def write(path, config):
    pd.DataFrame({"ID": ["a", "b"], "Name": ["Ann", "Bob"]}).to_csv(path / "in.csv", index=False)
    pd.DataFrame({"ID": ["a", "b"], "Note": ["typed", None]}).to_csv(path / "out.csv", index=False)
    base = {
        "referia_config_version": 2,
        "input": {"type": "csv", "filename": "in.csv", "index": "ID", "columns": ["Name"]},
        "output": {"type": "csv", "filename": "out.csv", "index": "ID", "columns": ["Note"]},
        "review": [{"field": "Note", "type": "Textarea"}],
    }
    (path / "_referia.yml").write_text(yaml.safe_dump({**base, **config}))


BLANKS = {
    "compute": [
        {
            "field": "Note",
            "function": "render_liquid",
            "args": {"template": "Hi {{ n }}"},
            "row_args": {"n": "Name"},
        }
    ]
}


def test_check_reports_warnings_and_the_config_stays_valid(tmp_path):
    write(tmp_path, BLANKS)
    (result,) = scan_configs(str(tmp_path))
    assert result["ok"] is True
    (message,) = result["warnings"]
    assert "only fills in blanks" in message
    assert message in format_text([result], str(tmp_path))
    assert json.loads(format_json([result], str(tmp_path)))["warning_count"] == 1


def test_check_uses_the_real_functions_of_the_profile(tmp_path):
    write(tmp_path, pre(function="extract_nothing"))
    (result,) = scan_configs(str(tmp_path))
    (message,) = result["warnings"]
    assert "not available here with compute_profile 'restricted'" in message
    write(tmp_path, pre())
    assert scan_configs(str(tmp_path))[0]["warnings"] == []


def test_a_config_without_computes_does_not_load_the_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(compute_rules, "profile_effects", lambda profile: pytest.fail("loaded"))
    write(tmp_path, {})
    assert scan_configs(str(tmp_path))[0]["warnings"] == []


def test_check_reports_a_profile_it_cannot_load(tmp_path):
    write(tmp_path, {**BLANKS, "compute_profile": "nonsense"})
    (result,) = scan_configs(str(tmp_path))
    assert result["ok"] is True
    assert "could not check the computes" in result["warnings"][0]


def web_messages(caplog, path):
    from referia.assess.web_review import WebReviewer

    with caplog.at_level(logging.WARNING, logger="referia.assess.web_review"):
        reviewer = WebReviewer(directory=str(path))
    records = [r for r in caplog.records if r.name == "referia.assess.web_review"]
    return reviewer, [r.getMessage() for r in records]


def test_the_web_reviewer_logs_the_same_warnings(tmp_path, caplog):
    write(tmp_path, BLANKS)
    (expected,) = scan_configs(str(tmp_path))[0]["warnings"]
    _reviewer, messages = web_messages(caplog, tmp_path)
    assert f"_referia.yml: {expected}" in messages


def test_a_fault_in_the_check_does_not_stop_a_review(tmp_path, caplog, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("broken check")

    monkeypatch.setattr(compute_rules, "compute_warnings", fail)
    write(tmp_path, BLANKS)
    reviewer, messages = web_messages(caplog, tmp_path)
    assert reviewer.index_list() == ["a", "b"]
    assert "_referia.yml: could not check the computes: broken check" in messages


def test_the_real_input_functions_are_lynguines_own(monkeypatch):
    monkeypatch.undo()
    names = compute_rules.input_effects()
    assert "render_liquid" in names
    assert "named_store_status" not in names
