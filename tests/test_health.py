"""Tests for the health endpoint."""

import pytest
from fastapi.testclient import TestClient

import mcp_siebel.http_server as http_server
from mcp_siebel.http_server import app

client = TestClient(app)
# A request from 127.0.0.1, like a probe on the same host.
loopback_client = TestClient(app, client=("127.0.0.1", 50000))


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_tools_are_listed():
    response = client.get("/tools")
    assert response.status_code == 200
    tool_names = {tool["name"] for tool in response.json()["tools"]}
    assert "authenticate" in tool_names
    assert "query_data" in tool_names
    assert "calculate_date" in tool_names


def test_health_reports_loaded_tools_and_spec():
    response = loopback_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    # number of tools loaded from the spec (all of them, enabled or not)
    assert body["tools"] == 30
    # the spec file the registry loaded from, and its mtime
    assert body["spec_path"].endswith("tool_specs.json")
    assert isinstance(body["spec_mtime"], (int, float))
    assert body["spec_mtime"] > 0


def test_remote_caller_without_token_gets_status_only():
    # CR-4: no token needed for /health, so the detail stays private.
    assert client.get("/health").json() == {"status": "ok"}


def test_remote_caller_with_api_token_gets_detail(monkeypatch):
    monkeypatch.setattr(http_server.settings, "api_token", "s3cret")
    assert client.get("/health", headers={"Authorization": "Bearer s3cret"}).json()["tools"] == 30
    assert client.get("/health", headers={"Authorization": "Bearer wrong"}).json() == {"status": "ok"}


@pytest.mark.parametrize("mode", ["public"])
def test_public_mode_restores_detail(monkeypatch, mode):
    monkeypatch.setattr(http_server.settings, "health_detail", mode)
    assert "auth_mode" in client.get("/health").json()
