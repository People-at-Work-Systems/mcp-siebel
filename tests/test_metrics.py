"""Tests for the Prometheus /metrics endpoint.

`/metrics` follows the same privacy rule as the `/health` detail
(`health_detail=private`, the default): loopback callers and bearers of
`MCP_API_TOKEN` see it; everyone else gets 403. It still needs no token on
its own — a Prometheus scraper on the same host works unchanged.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

import mcp_siebel.http_server as http_server
from mcp_siebel.http_server import app

client = TestClient(app)
loopback_client = TestClient(app, client=("127.0.0.1", 50000))


def test_loopback_caller_gets_metrics():
    response = loopback_client.get("/metrics")
    assert response.status_code == 200
    assert "http_requests_total" in response.text


def test_remote_caller_without_token_gets_403():
    # The TestClient's default address is not loopback — the request is
    # "remote" for the privacy rule.
    assert client.get("/metrics").status_code == 403


def test_remote_caller_with_api_token_gets_metrics(monkeypatch):
    monkeypatch.setattr(http_server.settings, "api_token", "s3cret")
    response = client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert response.status_code == 200
    assert "http_requests_total" in response.text
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 403
