"""The app factory and the /health endpoint of the skeleton."""

from __future__ import annotations

from fastapi.testclient import TestClient

from mcp_siebel_harness.app import create_app


def test_health_is_ok() -> None:
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_app_title_and_version() -> None:
    app = create_app()
    assert app.title == "mcp-siebel harness"
    assert app.version  # the package version, never empty
