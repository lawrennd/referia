"""A web page has a date, which moves on each day (CIP-0046)."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from referia.assess.web_review import WebReviewer
from referia.util import dates
from referia.web import routes as web_routes
from referia.web.app import create_app

from test_cip0046_run_date import _dated_stage, _summaries

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "overview_inline_list"
DAY = dt.date(2026, 10, 1)
NEXT = dt.date(2026, 10, 2)


@pytest.fixture
def clock(monkeypatch):
    """Set the day, for referia and for anything in lynguine that still reads the clock."""
    now = SimpleNamespace(day=DAY)

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.combine(now.day, dt.time(12), tzinfo=tz)

    fake = SimpleNamespace(datetime=Clock, date=dt.date, timezone=dt.timezone)
    monkeypatch.setattr("lynguine.util.dates.datetime", fake)
    monkeypatch.setattr(dates, "utc_today", lambda: now.day)
    return now


@pytest.fixture
def catalog(tmp_path) -> Path:
    """The example catalogue, with one item due on each of two days."""
    root = tmp_path / "catalog"
    shutil.copytree(EXAMPLE, root)
    spring, autumn = (
        {"sourceDirectory": name, "complete": False, "due": f"{day:%Y%m%d}"}
        for name, day in (("spring", DAY), ("autumn", NEXT))
    )
    (root / "info" / "overview-scores.yml").write_text(yaml.safe_dump([spring, autumn]))
    return root


def _titles(root: Path) -> dict[str, str]:
    return {n: yaml.safe_load((root / n / "_referia.yml").read_text())["title"]
            for n in ("spring", "autumn")}


@pytest.fixture(params=["folder", "single"])
def today_page(request, catalog, clock):
    """Open the Today view, served in a folder of configs or on its own."""
    if request.param == "folder":
        app, url = create_app(root=str(catalog)), "/today/"
    else:
        app, url = create_app(directory=str(catalog / "today")), "/"
    titles = _titles(catalog)

    with TestClient(app) as client:
        def shown() -> set[str]:
            page = client.get(url)
            assert page.status_code == 200, page.text
            return {name for name, title in titles.items() if title in page.text}

        yield SimpleNamespace(shown=shown, client=client, app=app, url=url)


def test_the_today_view_follows_the_day(today_page, clock):
    assert today_page.shown() == {"spring"}
    clock.day = NEXT
    assert today_page.shown() == {"autumn"}


def test_reload_moves_to_the_new_day(today_page, clock):
    today_page.shown()
    clock.day = NEXT
    url = today_page.url.rstrip("/")
    assert today_page.client.post(f"{url}/reload").status_code == 200
    (page,) = _open_reviewers(today_page.app)
    assert page.run_date == NEXT


def _open_reviewers(app) -> list:
    if app.state.reviewer is not None:
        return [app.state.reviewer]
    return [rev for _stamp, rev in app.state.reviewer_cache.values()]


# ---------------------------------------------------------------------------
# When a page moves to the new day
# ---------------------------------------------------------------------------

@pytest.fixture
def page(catalog, clock) -> WebReviewer:
    return WebReviewer("_referia.yml", str(catalog), run_date=dates.utc_today())


def test_a_page_keeps_its_date_while_something_is_unsaved(page, clock):
    page.set_index("spring")
    page.set_value("notes", "half done")
    clock.day = NEXT
    assert page.refresh_if_stale() is False
    assert (page.run_date, page.get_value("notes")) == (DAY, "half done")
    page.save_flows()
    assert page.run_date == DAY  # saving is a button, and does not move it
    assert page.refresh_if_stale() is True
    assert (page.run_date, page.get_value("notes")) == (NEXT, "half done")
    assert page.refresh_if_stale() is False


def test_a_reload_that_fails_leaves_the_date_to_match_the_data(page, clock, monkeypatch):
    clock.day = NEXT
    with monkeypatch.context() as m:
        m.setattr("referia.assess.data.CustomDataFrame.from_flow", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            page.refresh_if_stale()
    assert page.run_date == DAY
    assert page.refresh_if_stale() is True


def test_a_reviewer_with_no_date_is_not_given_one(catalog, clock):
    page = WebReviewer("01_one.md", str(_dated_study(catalog / "x", run_date="2024-05-06")))
    clock.day = NEXT
    assert page.refresh_if_stale() is False
    assert page.run_date is None


# ---------------------------------------------------------------------------
# Relative filters
# ---------------------------------------------------------------------------

def test_a_relative_filter_moves_with_the_page(page, clock):
    assert page.get_filter_state()["when"] == {"after": "2026-09-01", "before": "2026-10-31"}
    clock.day = NEXT
    # Until the page moves, its filters agree with the date of its data.
    assert page.get_filter_defaults()["when"]["after"] == "2026-09-01"
    page.refresh_if_stale()
    assert page.get_filter_state()["when"] == {"after": "2026-09-02", "before": "2026-11-01"}


def test_filters_that_the_user_chose_stay(page, clock):
    chosen = {"after": "2020-01-01", "before": ""}
    page.set_filter_state({**page.get_filter_state(), "when": chosen, "title": "x"})
    clock.day = NEXT
    page.refresh_if_stale()
    assert page.get_filter_state()["when"] == chosen
    assert page.get_filter_state()["title"] == "x"


def test_a_filter_that_was_removed_stays_removed(page, clock):
    page.set_filter_state({"title": "x"})
    clock.day = NEXT
    page.refresh_if_stale()
    assert page.get_filter_state() == {"title": "x"}


def test_a_page_whose_filters_were_never_read(page, clock):
    page._filter_state = None
    clock.day = NEXT
    page.refresh_if_stale()
    assert page.get_filter_state()["when"]["after"] == "2026-09-02"


# ---------------------------------------------------------------------------
# What a populate from a page records
# ---------------------------------------------------------------------------

def _dated_study(root: Path, batch: int | None = None, **params) -> Path:
    root.mkdir()
    (root / "items.json").write_text('[{"id": "r1"}, {"id": "r2"}]')
    _dated_stage(root, "01_one", {"type": "json", "filename": "items.json"}, "a.csv", "one", **params)
    if batch:
        path = root / "01_one.md"
        meta = yaml.safe_load(path.read_text().split("---")[1])
        meta["review"][1]["args"]["batch"] = batch
        path.write_text("---\n" + yaml.safe_dump(meta, sort_keys=False) + "---\n")
    return root


def _serve(root: Path) -> TestClient:
    return TestClient(create_app(user_file="01_one.md", directory=str(root)))


@pytest.mark.page_run_records
def test_a_populate_uses_and_records_the_pages_date(tmp_path, clock):
    root = _dated_study(tmp_path / "study")
    with _serve(root) as client:
        clock.day = NEXT  # pressing a button does not move the page
        assert client.post("/populate/_one", data={"index": "r1"}).status_code == 200
        reviewer = client.app.state.reviewer
        assert reviewer.get_value("one").startswith("2026-10-01 2026-10-01 2026-10-01")
    (summary,) = _summaries(root)
    assert (summary["source"], summary["run_date"]) == ("page", "2026-10-01")
    assert "run_date" not in summary["stages"][0]


@pytest.mark.page_run_records
def test_a_flow_with_its_own_date_records_that_for_its_page(tmp_path, clock):
    root = _dated_study(tmp_path / "study", run_date="2024-05-06")
    with _serve(root) as client:
        assert client.post("/populate/_one", data={"index": "r1"}).status_code == 200
    (summary,) = _summaries(root)
    assert summary["run_date"] == "2026-10-01"
    assert summary["stages"][0]["run_date"] == "2024-05-06"


@pytest.mark.page_run_records
def test_populate_all_that_passes_midnight_has_one_date(tmp_path, clock):
    root = _dated_study(tmp_path / "study", batch=1)
    with _serve(root) as client:
        assert client.post("/populate-all/_one").status_code == 200
        clock.day = NEXT
        assert client.post("/populate-all/_one").status_code == 200
    (summary,) = _summaries(root)
    assert (summary["state"], summary["run_date"]) == ("completed", "2026-10-01")
    assert summary["stages"][0]["buttons"][0]["rows_ok"] == 2
    assert (root / "a.csv").read_text().count(",2026-10-01 2026-10-01 2026-10-01") == 2


@pytest.mark.page_run_records
def test_populate_all_on_a_page_reopened_the_next_day_starts_a_new_run(tmp_path, clock):
    """The batches have different dates, so they cannot share a record."""
    root = _dated_study(tmp_path / "study", batch=1)
    with _serve(root) as client:
        client.post("/populate-all/_one")
        clock.day = NEXT
        assert client.get("/").status_code == 200
        client.post("/populate-all/_one")
    first, second = sorted(_summaries(root), key=lambda s: s["run_date"])
    assert (first["run_date"], first["state"]) == ("2026-10-01", "stopped")
    assert "continued as a new run" in first["error"]
    assert (second["run_date"], second["state"]) == ("2026-10-02", "completed")
    assert [s["stages"][0]["buttons"][0]["rows_ok"] for s in (first, second)] == [1, 1]


def test_a_page_without_a_date_has_none_to_record():
    assert web_routes._page_date_text(object()) is None
