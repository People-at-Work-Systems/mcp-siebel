"""The MCP client against a real MCP server running in-process (ASGI): the
user's token goes out on EVERY request and is re-fetched per request, tool
annotations map to the confirmation-relevant flags, tool errors are results,
and connection failures become one fixed, user-safe error."""

from __future__ import annotations

import asyncio

import httpx2
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from mcp_siebel_harness.config import McpConfig
from mcp_siebel_harness.mcp_client import McpSession, McpUnavailableError, _BearerAuth

URL = "http://localhost:8000/mcp"  # the SDK server's host check wants a port


def make_app():  # type: ignore[no-untyped-def]
    server = MCPServer("test-siebel", instructions="Use the tools.")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def count(entity: str) -> str:
        """Count records."""
        return f"42 {entity}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    def delete_it(row_id: str) -> str:
        """Delete a row."""
        return "deleted"

    @server.tool()
    def broken() -> str:
        """Always fails."""
        raise ValueError("nope")

    return server.streamable_http_app()


class RecordingApp:
    """ASGI wrapper that records the Authorization header of each request."""

    def __init__(self, app) -> None:  # type: ignore[no-untyped-def]
        self.app = app
        self.auth_headers: list[str | None] = []

    async def __call__(self, scope, receive, send):  # type: ignore[no-untyped-def]
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            value = headers.get(b"authorization")
            self.auth_headers.append(value.decode() if value else None)
        await self.app(scope, receive, send)

    @property
    def router(self):  # type: ignore[no-untyped-def]
        return self.app.router


def test_session_lists_tools_calls_tools_and_sends_a_fresh_token_each_request() -> None:
    recorder = RecordingApp(make_app())
    counter = {"n": 0}

    async def token() -> str:
        counter["n"] += 1
        return f"token-{counter['n']}"

    async def run():  # type: ignore[no-untyped-def]
        async with recorder.router.lifespan_context(recorder.app):
            http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=recorder), auth=_BearerAuth(token))
            async with McpSession(McpConfig(url=URL), token, http_client=http) as mcp:
                instructions = await mcp.instructions()
                tools = await mcp.list_tools()
                ok = await mcp.call_tool("count", {"entity": "accounts"})
                tool_error = await mcp.call_tool("broken", {})
            return instructions, tools, ok, tool_error

    instructions, tools, ok, tool_error = asyncio.run(run())

    assert instructions == "Use the tools."
    by_name = {t.name: t for t in tools}
    assert by_name["count"].read_only and not by_name["count"].destructive
    assert not by_name["delete_it"].read_only and by_name["delete_it"].destructive
    assert not by_name["broken"].read_only  # no annotation → not read-only → needs confirmation
    assert by_name["count"].description == "Count records."
    assert by_name["count"].input_schema["properties"]["entity"]["type"] == "string"
    assert ok.text == "42 accounts" and not ok.is_error
    assert tool_error.is_error  # a tool that ran and failed is a result, not an exception

    # Every request carried a bearer token, and each was fetched anew — a
    # refreshed token is picked up mid-session.
    assert recorder.auth_headers and all(h and h.startswith("Bearer token-") for h in recorder.auth_headers)
    assert len(set(recorder.auth_headers)) == len(recorder.auth_headers)


def test_unreachable_server_is_one_fixed_user_safe_error() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused to secret-host", request=request)

    async def run() -> None:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(refuse))

        async def token() -> str:
            return "t"

        async with McpSession(McpConfig(url="https://mcp.test/mcp"), token, http_client=http):
            pass

    with pytest.raises(McpUnavailableError) as excinfo:
        asyncio.run(run())
    assert "secret-host" not in str(excinfo.value)


def test_rejected_token_is_a_connection_error_not_a_crash() -> None:
    def unauthorized(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(401, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})

    async def run() -> None:
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(unauthorized))

        async def token() -> str:
            return "expired"

        async with McpSession(McpConfig(url="https://mcp.test/mcp"), token, http_client=http):
            pass

    with pytest.raises(McpUnavailableError):
        asyncio.run(run())
