"""A populate-all asks first when many rows would cost something or lose a result."""

from __future__ import annotations

import html
import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from referia.assess.compute import Compute
from referia.assess.runner import LOCAL_BUILTIN_FUNCTIONS, populate_all_question
from referia.web.app import create_app
from referia.web.render import render_populate_all_question, render_populate_progress_chip
from test_web_routes import _build_mock_reviewer

_REGISTRY = [
    {"name": "fetch", "effect": "external"},
    {"name": "add", "effect": "pure"},
    {"name": "document_segment"},
    {"name": "mystery"},
]


def _reviewer(n=30, *, filled=0, total=None, inputs=None):
    rows = [f"r{i}" for i in range(n)]
    frame = pd.DataFrame({"out": ["x"] * filled + [None] * (n - filled)}, index=rows)
    if inputs is not None:
        frame["points"] = inputs
    compute = SimpleNamespace(_compute_functions_list=lambda: _REGISTRY)
    return SimpleNamespace(
        _data=SimpleNamespace(_d={"cache": frame}, _compute=compute),
        index_list=lambda: [f"r{i}" for i in range(total or n)],
    ), rows


def _spec(function="fetch", **args):
    return {
        "type": "PopulateButton",
        "field": "_go",
        "args": {
            "description": "Go", "target": "out",
            "compute": {"function": function, "field": "out"}, **args,
        },
    }


def _ask(reviewer_rows, spec, **kwargs):
    reviewer, rows = reviewer_rows
    return populate_all_question(reviewer, "_go", spec, rows, **kwargs)


class TestWhenToAsk:
    def test_external_work_on_many_rows(self):
        question = _ask(_reviewer(30), _spec())
        assert (question.n_rows, question.external, question.filtered) == (30, True, False)

    @pytest.mark.parametrize("function", ["add", "document_segment"])
    def test_local_work_is_not_asked_about(self, function):
        assert _ask(_reviewer(5000), _spec(function)) is None

    @pytest.mark.parametrize("function", ["mystery", "not_registered"])
    def test_an_unknown_effect_is_not_taken_as_none(self, function):
        question = _ask(_reviewer(30), _spec(function))
        assert question.unknown and not question.external

    def test_any_external_step_counts(self):
        steps = [{"function": "add", "field": "a"}, {"function": "fetch", "field": "out"}]
        assert _ask(_reviewer(30), _spec(compute=steps)).external

    def test_one_batch_is_not_asked_about(self):
        assert _ask(_reviewer(10), _spec()) is None
        assert _ask(_reviewer(11), _spec()).n_rows == 11
        assert _ask(_reviewer(11), _spec(batch=20)) is None
        assert _ask(_reviewer(11), _spec(batch=0)) is not None  # everything in one batch

    def test_only_rows_that_would_run_are_counted(self):
        assert _ask(_reviewer(30, filled=12), _spec()).n_rows == 18
        assert _ask(_reviewer(30, filled=25), _spec()) is None
        inputs = [[1]] * 15 + [None] * 15
        assert _ask(_reviewer(30, inputs=inputs), _spec(skip_empty="points")).n_rows == 15
        # On a first run the target column does not exist yet.
        reviewer, rows = _reviewer(30, inputs=inputs)
        del reviewer._data._d["cache"]["out"]
        assert _ask((reviewer, rows), _spec(skip_empty="points")).n_rows == 15

    def test_replacing_results_is_asked_about_even_if_local(self):
        question = _ask(_reviewer(30, filled=12), _spec("add", skip_filled=False))
        assert (question.n_rows, question.n_replaced) == (30, 12)
        assert _ask(_reviewer(30), _spec("add", skip_filled=False)) is None
        done = {f"r{i}" for i in range(25)}
        assert _ask(_reviewer(30, filled=30), _spec(skip_filled=False), overwrite_seen=done) is None

    def test_whole_table_work_is_one_call(self):
        assert _ask(_reviewer(30), _spec(grain="corpus")) is None

    def test_says_whether_a_filter_is_set(self):
        assert _ask(_reviewer(30, total=100), _spec()).filtered

    def test_confirm_setting(self):
        assert _ask(_reviewer(30), _spec(confirm=False)) is None
        assert _ask(_reviewer(30), _spec(confirm="no")) is None
        assert _ask(_reviewer(2), _spec("add", confirm=True)).n_rows == 2
        assert _ask(_reviewer(1), _spec("add", confirm=True)) is None
        assert _ask(_reviewer(30), _spec("add", confirm="Slow.")).note == "Slow."
        assert _ask(_reviewer(5), _spec("add", confirm="Slow.")) is None

    def test_every_builtin_says_what_it_affects_or_is_listed_as_local(self):
        functions = Compute.__new__(Compute)._compute_functions_list()
        undeclared = {f["name"] for f in functions if not f.get("effect")}
        undeclared = {name for name in undeclared if not name.startswith("llm_")}
        assert undeclared <= LOCAL_BUILTIN_FUNCTIONS


class TestMarkup:
    def test_question_text(self):
        question = _ask(_reviewer(1516), _spec(confirm="<b>3</b> each."))
        text = render_populate_all_question("Fetch <all>", "_go", question)
        assert "<strong>Fetch &lt;all&gt;</strong> will run on 1,516 rows, with no filter set." in text
        assert "It uses an outside service." in text
        assert "&lt;b&gt;3&lt;/b&gt; each." in text

    def test_the_answer_is_carried_by_every_later_request(self):
        sent = 'hx-vals="{&quot;confirmed&quot;: 30}"'
        common = dict(label="Go", field="_go", n_done=10, n_total=30)
        running = render_populate_progress_chip(**common, chain=True, confirmed=30)
        assert running.count(sent) == 2  # the next batch, and Pause
        assert sent in render_populate_progress_chip(**common, paused=True, confirmed=30)
        assert "hx-vals" not in render_populate_progress_chip(**common, chain=True)


class TestRoute:
    @pytest.fixture
    def served(self):
        reviewer = _build_mock_reviewer()
        rows = [f"r{i}" for i in range(25)]
        values = dict.fromkeys(rows)
        current = {"idx": rows[0]}
        spec = _spec()
        reviewer.get_widget_specs.return_value = [spec]
        reviewer.get_review_specs.return_value = [spec]
        reviewer.working_indices.side_effect = lambda: list(rows)
        reviewer.index_list.side_effect = lambda: list(rows)
        reviewer.set_index.side_effect = lambda idx: current.update(idx=idx)
        reviewer.get_index.side_effect = lambda: current["idx"]
        reviewer.get_value.side_effect = lambda col: values[current["idx"]]
        reviewer.run_populate.side_effect = lambda spec: values.update({current["idx"]: "x"})
        with patch("referia.assess.web_review.WebReviewer", return_value=reviewer):
            app = create_app(user_file="_referia.yml", directory="/tmp")
            with TestClient(app) as client:
                yield client, reviewer, rows

    @staticmethod
    def _sent(text):
        return json.loads(html.unescape(re.search(r'hx-vals="([^"]+)"', text)[1]))

    def test_nothing_runs_until_confirmed_then_it_is_asked_once(self, served):
        client, reviewer, _rows = served
        asked = client.post("/populate-all/_go").text
        assert 'id="populate-all-question"' in asked and "25 rows" in asked
        reviewer.run_populate.assert_not_called()

        answer = self._sent(asked)
        for expected in (10, 20, 25):
            text = client.post("/populate-all/_go", data=answer).text
            assert "populate-all-question" not in text
            assert reviewer.run_populate.call_count == expected
            if expected < 25:
                answer = self._sent(text)

    def test_pause_and_resume_keep_the_answer(self, served):
        client, reviewer, _rows = served
        answer = self._sent(client.post("/populate-all/_go", data={"confirmed": 25}).text)
        paused = client.post("/populate-all/_go/pause", data=answer).text
        assert "Resume" in paused
        client.post("/populate-all/_go", data=self._sent(paused))
        assert reviewer.run_populate.call_count == 20

    def test_asks_again_when_more_rows_come_into_view(self, served):
        client, reviewer, rows = served
        agreed = self._sent(client.post("/populate-all/_go").text)
        rows.extend(f"s{i}" for i in range(50))
        assert "75 rows" in client.post("/populate-all/_go", data=agreed).text
        reviewer.run_populate.assert_not_called()

    @pytest.mark.parametrize("value", ["", "yes", "-5", "1e9"])
    def test_a_malformed_answer_is_no_answer(self, served, value):
        client, reviewer, _rows = served
        assert "populate-all-question" in client.post("/populate-all/_go", data={"confirmed": value}).text
        reviewer.run_populate.assert_not_called()
