"""Registry auth-mode rules + SiebelClient oauth2 behaviour + packaging boundary.

* oauth2 registry: the session tool's schema is forced empty on every load —
  bundled spec and operator spec alike; a reload cannot weaken it; callers
  supplying identity arguments are rejected.
* SiebelClient: bearer headers from the provider, GET-only one-shot 401 retry
  (writes are never replayed — in sso mode too), log redaction, ViewMode
  opt-in, bo_fallback, on_success hook.
* Packaging boundary: src never imports tests/dev, and the server has no
  login/redirect/callback/registration route.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.siebel_client import SiebelClient, SiebelError
from mcp_siebel.tools import ToolRegistry

pytestmark = pytest.mark.asyncio

_REAL_ASYNC_CLIENT = httpx.AsyncClient
# The true original __init__, snapshotted at import (attribute reads at restore
# time would pick up whatever patch is currently active).
_REAL_INIT = httpx.AsyncClient.__init__
SIEBEL_BASE = "https://siebel.test.example/siebel/v1.0"


# --------------------------------------------------------------------------- #
# Registry: oauth2 mode rules
# --------------------------------------------------------------------------- #


def _oauth2_registry(tmp_path, session_tool: dict | None = None) -> ToolRegistry:
    if session_tool is not None:
        spec = {
            "tools": {
                "authenticate": {
                    "description": "session tool",
                    "kind": "python",
                    "enabled": True,
                    "establishes_session": True,
                    "handler": "mcp_siebel.handlers.auth:_authenticate",
                    **session_tool,
                }
            }
        }
        path = tmp_path / "spec.json"
        path.write_text(json.dumps(spec))
        return ToolRegistry(AppSettings(_env_file=None, tools_spec_path=str(path)), auth_mode="oauth2")
    return ToolRegistry(AppSettings(_env_file=None), auth_mode="oauth2")


def test_oauth2_mode_forces_empty_session_schema() -> None:
    registry = ToolRegistry(AppSettings(_env_file=None), auth_mode="oauth2")
    tools = registry.list_tools()
    session_tool = next(t for t in tools if t["name"] == registry.session_tool_name)
    assert session_tool["input_schema"]["properties"] == {}
    assert session_tool["input_schema"]["additionalProperties"] is False


async def test_oauth2_mode_session_tool_arguments_rejected() -> None:
    registry = ToolRegistry(AppSettings(_env_file=None), auth_mode="oauth2")
    result = await registry.call(
        registry.session_tool_name, {"username": "someone", "password": "x"}, None
    )
    assert result.get("isError") is True
    assert "Invalid arguments" in result["content"][0]["text"]


def test_oauth2_mode_operator_spec_cannot_weaken_session_tool(tmp_path) -> None:
    """An operator spec that (re-)adds identity properties to the session tool
    loads — with the schema forced empty anyway (hot-reload included)."""
    registry = _oauth2_registry(
        tmp_path,
        session_tool={
            "input_schema": {
                "type": "object",
                "properties": {"username": {"type": "string"}},
                "required": ["username"],
            }
        },
    )
    tools = registry.list_tools()
    session_tool = next(t for t in tools if t["name"] == registry.session_tool_name)
    assert session_tool["input_schema"]["properties"] == {}


def test_sso_mode_keeps_session_tool_schema() -> None:
    registry = ToolRegistry(AppSettings(_env_file=None))
    tools = registry.list_tools()
    session_tool = next(t for t in tools if t["name"] == registry.session_tool_name)
    assert "username" in session_tool["input_schema"]["properties"]


# --------------------------------------------------------------------------- #
# SiebelClient: bearer, retry, log hygiene, view mode
# --------------------------------------------------------------------------- #


class _StubProvider:
    def __init__(self) -> None:
        self.tokens = ["token-1", "token-2", "token-3"]
        self.refresh_calls = 0

    async def token(self) -> str:
        return self.tokens[0]

    async def refresh(self) -> str:
        self.refresh_calls += 1
        self.tokens.insert(0, f"token-refreshed-{self.refresh_calls}")
        return self.tokens[0]


def _bearer_client(provider: _StubProvider, handler) -> SiebelClient:
    client = SiebelClient(
        base_url=SIEBEL_BASE,
        auth_mode="bearer",
        token_provider=provider,
        verify_tls=True,
    )
    # Route httpx through the mock transport without patching the module: the
    # client builds an AsyncClient per request with verify/timeout kwargs.
    # Restore first so repeated use within one test never nests patches.
    _restore_httpx()
    original_init = _REAL_INIT

    def patched_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        original_init(self, *args, **kwargs)

    httpx.AsyncClient.__init__ = patched_init  # type: ignore[method-assign]
    return client


def _restore_httpx() -> None:
    httpx.AsyncClient.__init__ = _REAL_INIT  # type: ignore[method-assign]


@pytest.fixture(autouse=True)
def _restore_httpx_after_each():
    yield
    _restore_httpx()


async def test_bearer_client_sends_provider_token() -> None:
    seen: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization", ""))
        return httpx.Response(200, json={})

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    await client._request("GET", "/data/x")
    assert seen == ["Bearer token-1"]


async def test_401_get_retried_once_after_refresh() -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers.get("authorization", ""))
        if len(calls) == 1:
            return httpx.Response(401, text="session expired")
        return httpx.Response(200, json={})

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    await client._request("GET", "/data/x")
    assert len(calls) == 2
    assert calls[0] == "Bearer token-1"
    assert calls[1] == "Bearer token-refreshed-1"
    assert provider.refresh_calls == 1


async def test_401_get_retry_also_fails_cleanly_when_still_401() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="expired")

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    with pytest.raises(SiebelError):
        await client._request("GET", "/data/x")


async def test_write_requests_are_never_retried() -> None:
    """POST/PUT/DELETE get no second attempt after a 401 — a write may have
    acted on the server before failing, replaying could duplicate it. The same
    rule now applies to the sso client (0.2.2 replayed writes)."""
    calls: list[tuple[str, str]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.headers.get("authorization", "")))
        return httpx.Response(401, text="expired")

    for method in ("POST", "PUT", "DELETE"):
        calls.clear()
        provider = _StubProvider()
        client = _bearer_client(provider, handler)
        with pytest.raises(SiebelError):
            await client._request(method, "/data/x", body={"a": 1} if method == "PUT" else None)
        assert len(calls) == 1, f"{method} must not be replayed"

    # And the sso client (the 0.2.2 write replay, B4):
    calls.clear()
    sso = SiebelClient(base_url=SIEBEL_BASE, auth_mode="sso", sso_username="u")
    sso2 = _bearer_client(_StubProvider(), handler)  # patch httpx through the helper
    del sso2
    with pytest.raises(SiebelError):
        await sso._request("PUT", "/data/x", body={"a": 1})
    assert [c[0] for c in calls] == ["PUT"]


async def test_error_log_redacts_tokens(caplog: pytest.LogCaptureFixture) -> None:
    """Siebel error bodies are truncated and masked in the log — a synthetic
    marker must never appear (WP7 log-hygiene check)."""
    marker = "Bearer SUPER-SECRET-MARKER-1234"
    body = {"detail": f"failed with {marker}", "padding": "x" * 2000}

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text=json.dumps(body))

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    with caplog.at_level(logging.ERROR, logger="mcp-siebel"):
        with pytest.raises(SiebelError):
            await client._request("GET", "/data/x")
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert marker not in logged
    assert "<redacted>" in logged
    assert "truncated" in logged or len(logged) < 1000


async def test_view_mode_omitted_by_default() -> None:
    """Existing callers keep the exact 0.2.2 request shape: no ViewMode param."""
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"items": []})

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    await client.query("Account", "Account")
    await client.query_child_records("Account", "Account", "1", "Contact")
    assert all("ViewMode" not in params for params in seen)


async def test_view_mode_sent_when_configured() -> None:
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"items": []})

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    await client.query("Employee ERM", "Employee", view_mode="Organization")
    assert seen[0]["ViewMode"] == "Organization"


async def test_bo_fallback_disabled_reraises() -> None:
    """bo_fallback=False keeps parent and child in one business object: the
    SBL-EAI-50257 fallback must not kick in for the lookup."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="SBL-EAI-50257: not REST enabled")

    provider = _StubProvider()
    client = _bearer_client(provider, handler)
    with pytest.raises(SiebelError):
        await client.query("Employee ERM", "Employee", bo_fallback=False)

    # Default keeps the 0.2.2 fallback.
    calls: list[str] = []

    async def fallback_handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url.path))
        if len(calls) == 1:
            return httpx.Response(500, text="SBL-EAI-50257: not REST enabled")
        return httpx.Response(200, json={"items": []})

    provider2 = _StubProvider()
    client2 = _bearer_client(provider2, fallback_handler)
    await client2.query("Employee ERM", "Employee")
    assert len(calls) == 2


async def test_on_success_hook_fires_once() -> None:
    fired: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    provider = _StubProvider()
    client = SiebelClient(
        base_url=SIEBEL_BASE,
        auth_mode="bearer",
        token_provider=provider,
        on_success=lambda: fired.append(1),
    )
    original_init = httpx.AsyncClient.__init__

    def patched_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        original_init(self, *args, **kwargs)

    httpx.AsyncClient.__init__ = patched_init  # type: ignore[method-assign]
    try:
        await client._request("GET", "/data/x")
        await client._request("GET", "/data/x")
        # The hook fires on every success; the caller decides what it records.
        assert fired == [1, 1]
    finally:
        _restore_httpx()


# --------------------------------------------------------------------------- #
# Packaging boundary
# --------------------------------------------------------------------------- #


def test_src_never_imports_tests_or_dev() -> None:
    """No module under src/mcp_siebel imports tests.* or dev.* — test helpers
    and the edge sandbox never become server dependencies."""
    from pathlib import Path

    src = Path(__file__).parent.parent / "src" / "mcp_siebel"
    offenders: list[str] = []
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import tests", "from tests", "import dev", "from dev")):
                offenders.append(f"{path}:{line.strip()}")
    assert not offenders, f"src must not import tests/dev: {offenders}"


def test_no_login_redirect_or_registration_routes() -> None:
    """The server has no login, redirect, callback or client-registration
    endpoint — sign-in happens at the edge, never here."""
    import mcp_siebel.http_server as http_server

    forbidden = {"/login", "/callback", "/redirect", "/register", "/authorize", "/oauth/token"}
    paths = {getattr(route, "path", None) for route in http_server.app.routes}
    assert not (paths & forbidden), f"forbidden auth endpoints present: {paths & forbidden}"
