"""Sessions without a session tool (0.2.3): created by the transport for the
resolved caller.

* ``establishes_session`` is gone — a spec (bundled or operator) carrying it is
  a load error with an explanatory message; no tool property may be named like
  a credential or a session id (case-insensitive).
* stdio: one process session for the configured development user; no session_id
  schema injection; no session id in any result.
* SSE: one session per connection, reused across that connection's calls.
* REST: the body carries only ``arguments``; a ``session_id`` body is rejected
  with 400; the ``/sessions`` routes are gone; sso mode runs on the shared dev
  session.
* ``bind_dev_session`` builds the right client per mode (SSO header client for
  the dev user, demo session in demo mode).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from mcp_siebel.auth_config import load_auth_config
from mcp_siebel.config import AppSettings
from mcp_siebel.sessions import bind_dev_session
from mcp_siebel.tools import SessionContext, ToolRegistry, _SpecError

# --------------------------------------------------------------------------- #
# Loader rules
# --------------------------------------------------------------------------- #


def test_bundled_spec_has_no_session_tool() -> None:
    """The bundled spec loads without any session tool; the registry exposes no
    session-tool name."""
    registry = ToolRegistry(AppSettings())
    names = {t["name"] for t in registry.list_tools()}
    assert "authenticate" not in names
    assert not hasattr(registry, "session_tool_name")
    assert not hasattr(registry.snapshot(), "session_tool_name")


def test_bundled_spec_has_no_credential_properties() -> None:
    """The loader rule holds for the bundled spec: no tool property is named
    like a credential or a session id."""
    ToolRegistry(AppSettings())  # a violation would abort construction


def _spec_with_extra_tool(tmp_path, entry: dict, name: str = "extra_tool") -> ToolRegistry:
    import json

    path = tmp_path / "spec.json"
    path.write_text(json.dumps({"$defs": {}, "tools": {name: entry}}), encoding="utf-8")
    settings = AppSettings()
    settings.tools_spec_path = str(path)
    return ToolRegistry(settings)


def _entry(props: dict) -> dict:
    return {
        "description": "test tool",
        "kind": "python",
        "enabled": True,
        "handler": "mcp_siebel.handlers.records:_aggregate_data",
        "input_schema": {"type": "object", "properties": props},
    }


def test_establishes_session_is_a_load_error(tmp_path) -> None:
    """``establishes_session`` was removed in 0.2.3 — sessions are created by
    the transport. A spec still carrying it fails the load with a message that
    says so."""
    with pytest.raises(_SpecError, match="establishes_session") as excinfo:
        _spec_with_extra_tool(tmp_path, {**_entry({}), "establishes_session": True})
    assert "transport" in str(excinfo.value)


@pytest.mark.parametrize(
    "prop",
    [
        "username",
        "password",
        "passwd",
        "token",
        "access_token",
        "secret",
        "credential",
        "session_id",
        "USERNAME",
        "Token",
        "Session_Id",
    ],
)
def test_credential_property_is_a_load_error(tmp_path, prop: str) -> None:
    """No tool takes a username, password, token, secret, credential or
    session id — as a caller-supplied property that is a load error."""
    with pytest.raises(_SpecError, match=prop):
        _spec_with_extra_tool(tmp_path, _entry({prop: {"type": "string"}}))


def test_credential_property_via_ref_is_a_load_error(tmp_path) -> None:
    """The rule checks the resolved schema, so a credential-like property
    hidden behind a ``$ref`` is caught too."""
    import json

    path = tmp_path / "spec.json"
    path.write_text(
        json.dumps(
            {
                "$defs": {"cred": {"type": "string", "description": "hidden"}},
                "tools": {"extra_tool": _entry({"access_token": {"$ref": "#/$defs/cred"}})},
            }
        ),
        encoding="utf-8",
    )
    settings = AppSettings()
    settings.tools_spec_path = str(path)
    with pytest.raises(_SpecError, match="access_token"):
        ToolRegistry(settings)


def test_credential_property_nested_is_a_load_error(tmp_path) -> None:
    """The rule walks nested object properties: a credential argument hidden
    one level down (``filter.password``) is caught, not just top-level ones."""
    entry = _entry({"filter": {"type": "object", "properties": {"password": {"type": "string"}}}})
    with pytest.raises(_SpecError, match="password"):
        _spec_with_extra_tool(tmp_path, entry)


def test_require_auth_names_no_tool() -> None:
    """Without a session the framework's auth error is name-free and names no
    session tool."""
    from mcp_siebel.common import _require_auth
    from mcp_siebel.tools import ToolContext

    result = _require_auth(ToolContext(settings=AppSettings(), session=None))
    assert result.get("isError") is True
    assert result["content"][0]["text"] == "No Siebel session for this connection."


# --------------------------------------------------------------------------- #
# bind_dev_session — the development user's client (sso_header mode)
# --------------------------------------------------------------------------- #


def _dev_settings(**overrides: object) -> AppSettings:
    base: dict = {
        "base_url": "https://siebel.example.com/siebel/v1.0",
        "demo_enabled": False,
        "sso_dev_user": "DEVX",
    }
    base.update(overrides)
    return AppSettings(_env_file=None, **base)  # type: ignore[arg-type]


def test_bind_dev_session_builds_sso_client_for_dev_user() -> None:
    settings = _dev_settings()
    auth = load_auth_config(settings)
    session = SessionContext(session_id="s")
    bind_dev_session(session, settings, auth)
    assert session.username == "DEVX"
    assert session.demo_authenticated is False
    assert session.client is not None
    # The SSO client carries the dev user and the configured header name.
    assert session.client.sso_username == "DEVX"
    assert session.client.sso_header_name == "SBL_USER"
    assert session.cache is not None
    assert session.identity is not None and session.identity.kind == "trusted_header"


def test_bind_dev_session_uses_configured_header_name(tmp_path, monkeypatch) -> None:
    import json

    from mcp_siebel.config import config_file_path

    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "auth": {
                    "version": 1,
                    "environment": "dev",
                    "mode": "sso_header",
                    "sso_header": {"header_name": "X-SIEBEL-USER"},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SIEBEL_CONFIG", str(path))
    settings = _dev_settings()
    auth = load_auth_config(settings)
    assert config_file_path() == str(path)
    session = SessionContext(session_id="s")
    bind_dev_session(session, settings, auth)
    assert session.client is not None
    assert session.client.sso_header_name == "X-SIEBEL-USER"


def test_bind_dev_session_in_demo_mode_has_no_client() -> None:
    """Demo mode marks the session and builds no Siebel client; the login is
    the configured development user (the sso_header startup rule requires it,
    even in demo mode)."""
    settings = _dev_settings(demo_enabled=True)
    auth = load_auth_config(settings)
    session = SessionContext(session_id="s")
    bind_dev_session(session, settings, auth)
    assert session.demo_authenticated is True
    assert session.client is None
    assert session.username == "DEVX"


def test_bind_dev_session_demo_falls_back_to_demo_login() -> None:
    """The login falls back to 'demo' when no development user is configured
    (defensive: the startup rule normally requires one)."""
    from mcp_siebel.auth_config import AuthConfig, AuthRuntime, SsoHeaderConfig

    settings = _dev_settings(demo_enabled=True, sso_dev_user="")
    auth = AuthRuntime(
        config=AuthConfig(version=1, environment="dev", mode="sso_header", sso_header=SsoHeaderConfig())
    )
    session = SessionContext(session_id="s")
    bind_dev_session(session, settings, auth)
    assert session.username == "demo"


def test_bind_dev_session_is_idempotent() -> None:
    settings = _dev_settings()
    auth = load_auth_config(settings)
    session = SessionContext(session_id="s")
    bind_dev_session(session, settings, auth)
    client = session.client
    bind_dev_session(session, settings, auth)
    assert session.client is client


# --------------------------------------------------------------------------- #
# stdio — one process session, no session ids on the wire
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_stdio_reuses_one_process_session() -> None:
    import mcp_siebel.stdio as stdio

    first = stdio._process_session()
    second = stdio._process_session()
    assert first is second
    assert first.username == stdio.settings.sso_dev_user
    assert first.client is not None


@pytest.mark.asyncio
async def test_stdio_call_uses_the_process_session() -> None:
    import mcp_siebel.stdio as stdio

    params = SimpleNamespace(name="get_query_syntax", arguments={})
    result = await stdio._call_tool(SimpleNamespace(), params)  # type: ignore[arg-type]
    assert not result.is_error
    # No session id is appended to any result.
    assert not any("session_id:" in c.text for c in result.content if hasattr(c, "text"))


@pytest.mark.asyncio
async def test_stdio_serves_no_session_id_property() -> None:
    import mcp_siebel.stdio as stdio

    tools = (await stdio._list_tools(SimpleNamespace(), None)).tools  # type: ignore[arg-type]
    assert tools
    for tool in tools:
        assert "session_id" not in tool.input_schema.get("properties", {})


# --------------------------------------------------------------------------- #
# SSE — one session per connection
# --------------------------------------------------------------------------- #


def test_sse_session_is_per_connection() -> None:
    import mcp_siebel.http_server as http_server

    class _FakeSdkSession:  # weakref-able stand-in for an SDK session object
        pass

    connection_a, connection_b = _FakeSdkSession(), _FakeSdkSession()
    first = http_server._sse_session(connection_a)
    assert http_server._sse_session(connection_a) is first
    assert http_server._sse_session(connection_b) is not first
    assert first.username == http_server.settings.sso_dev_user


# --------------------------------------------------------------------------- #
# REST — arguments only, sessions bound to the caller
# --------------------------------------------------------------------------- #


def test_rest_body_with_session_id_is_rejected_with_400() -> None:
    import mcp_siebel.http_server as http_server

    client = TestClient(http_server.app)
    response = client.post("/tools/get_query_syntax", json={"session_id": "anything", "arguments": {}})
    assert response.status_code == 400
    assert "bound to the caller" in response.json()["detail"]


def test_rest_sessions_routes_are_gone() -> None:
    import mcp_siebel.http_server as http_server

    client = TestClient(http_server.app)
    assert client.post("/sessions", json={}).status_code == 404
    assert client.get("/sessions/whatever").status_code == 404


def test_rest_call_needs_no_session_establishment() -> None:
    import mcp_siebel.http_server as http_server

    client = TestClient(http_server.app)
    response = client.post("/tools/get_query_syntax", json={"arguments": {}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "session_id" not in body


def test_rest_sso_uses_one_shared_dev_session() -> None:
    import mcp_siebel.http_server as http_server

    first = http_server._dev_rest_session()
    second = http_server._dev_rest_session()
    assert first is second
    assert first.username == http_server.settings.sso_dev_user
    assert first.client is not None
