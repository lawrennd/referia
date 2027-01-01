"""The ``/variants`` page (CIP-0032) was replaced by the pipeline page (CIP-0045)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from referia.web.app import create_app

from test_cip002f_runner_write_guard import _primary


def test_variants_leads_to_the_pipeline_page(tmp_path):
    root = _primary(tmp_path / "study")
    with TestClient(create_app(root=str(root))) as client:
        moved = client.get("/variants", follow_redirects=False)
        assert moved.status_code == 307
        assert moved.headers["location"] == "/_pipeline"
        assert "Pipeline: study" in client.get("/variants").text
