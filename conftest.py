"""Shared pytest fixtures."""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "page_run_records: let page presses write _runs/<run_id>/run.yml",
    )


@pytest.fixture(autouse=True)
def _no_page_run_records(request, monkeypatch):
    """Route tests serve ``/tmp``; keep page run summaries out of it by default."""
    if request.node.get_closest_marker("page_run_records"):
        return
    try:
        from referia.web import populate
    except ImportError:
        return
    monkeypatch.setattr(populate, "_page_run_target", lambda *_a, **_k: None)
