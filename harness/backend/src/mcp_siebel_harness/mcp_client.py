"""The harness's MCP client: Streamable HTTP to mcp-siebel with the signed-in
user's access token (PLAN.md sections 6.2 and 8.4).

Talks to the server only through the public MCP interface, like any other
client — the harness never imports the server package. The ``Authorization``
header is set on *every* HTTP request from a token provider, so a long tool
loop always sends the current (possibly just-refreshed) access token and never
a stale copy; the token exists only in memory.

One ``McpSession`` per chat turn: it initialises, reads the server's
instructions and tool list (annotations included) and calls tools. The tool
list the model sees is frozen per conversation by the caller, not here.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from .config import McpConfig

log = logging.getLogger("mcp_siebel_harness.mcp")

TokenProvider = Callable[[], Awaitable[str]]


class McpUnavailableError(Exception):
    """The MCP server could not be reached or the protocol failed — as opposed
    to a tool that ran and reported an error (that is a ``ToolOutput`` with
    ``is_error``). The message is safe to show to the user."""


@dataclass(frozen=True)
class ToolInfo:
    """A server tool as the harness needs it: what to offer the model, and the
    annotations the confirmation and (WP6) role policy decide on."""

    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool  # readOnlyHint is true — anything else needs confirmation
    destructive: bool


@dataclass(frozen=True)
class ToolOutput:
    text: str
    is_error: bool


class ToolBackend(Protocol):
    """What the agent needs from an MCP connection (and what tests fake)."""

    async def instructions(self) -> str: ...

    async def list_tools(self) -> list[ToolInfo]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput: ...


class _BearerAuth(httpx2.Auth):
    def __init__(self, provider: TokenProvider) -> None:
        self._provider = provider

    async def async_auth_flow(self, request: httpx2.Request) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {await self._provider()}"
        yield request


class McpSession:
    """An open MCP connection (``async with McpSession(...) as mcp``)."""

    def __init__(
        self,
        config: McpConfig,
        token_provider: TokenProvider,
        *,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._token_provider = token_provider
        self._http_client = http_client
        self._stack = contextlib.AsyncExitStack()
        self._client: Client | None = None

    async def __aenter__(self) -> McpSession:
        try:
            http = self._http_client or httpx2.AsyncClient(
                auth=_BearerAuth(self._token_provider),
                verify=self._config.ca_bundle or True,
                timeout=httpx2.Timeout(30, read=300),
            )
            await self._stack.enter_async_context(http)
            self._client = await self._stack.enter_async_context(
                Client(streamable_http_client(self._config.url, http_client=http))
            )
        except Exception as exc:
            await self._stack.aclose()
            log.warning("MCP connection failed: %s", type(exc).__name__)
            raise McpUnavailableError("The Siebel tool server is not reachable right now.") from exc
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        with contextlib.suppress(Exception):  # closing must not mask the turn's own outcome
            await self._stack.aclose()

    @property
    def _c(self) -> Client:
        assert self._client is not None, "McpSession used outside 'async with'"
        return self._client

    async def instructions(self) -> str:
        return self._c.instructions or ""

    async def list_tools(self) -> list[ToolInfo]:
        tools: list[ToolInfo] = []
        cursor: str | None = None
        try:
            while True:
                page = await self._c.list_tools(cursor=cursor)
                for tool in page.tools:
                    hints = tool.annotations
                    tools.append(
                        ToolInfo(
                            name=tool.name,
                            description=tool.description or "",
                            input_schema=dict(tool.input_schema),
                            read_only=bool(hints and hints.read_only_hint is True),
                            destructive=bool(hints and hints.destructive_hint is True),
                        )
                    )
                cursor = page.next_cursor
                if not cursor:
                    return tools
        except Exception as exc:
            log.warning("MCP tools/list failed: %s", type(exc).__name__)
            raise McpUnavailableError("The Siebel tool server is not reachable right now.") from exc

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        try:
            result = await self._c.call_tool(name, arguments)
        except Exception as exc:
            log.warning("MCP tools/call failed: %s", type(exc).__name__)
            raise McpUnavailableError("The Siebel tool server is not reachable right now.") from exc
        text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
        if not text and result.structured_content is not None:
            text = str(result.structured_content)
        return ToolOutput(text=text or "(no output)", is_error=bool(result.is_error))
