#!/usr/bin/env python3
"""Stdio MCP launcher for Claude Desktop.

Claude Desktop (or any stdio MCP client) runs this via the ``mcp-siebel``
console script and communicates over stdio. Environment variables are read
from the process environment (set in ``claude_desktop_config.json`` or
inherited from the shell).

Required env vars (same as the HTTP server):
    SIEBEL_BASE_URL           e.g. https://siebel.example.com/siebel/v1.0
    SIEBEL_SSO_DEV_USER       the development user the SSO header carries
                              (stdio is sso_header mode, dev only)

Optional:
    SIEBEL_DEFAULT_PAGE_SIZE  20 (default)
    SIEBEL_SYSTEM_PROMPT_PATH  override the bundled system prompt file
    SIEBEL_CONFIG             the consolidated JSON config file
                              (flat settings plus the auth section)
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.server import NotificationOptions, Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ContentBlock,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
    ToolAnnotations,
)

from .auth_config import load_auth_config
from .config import load_settings
from .notifications import McpSessionBroadcaster, make_spec_changed_hook
from .sessions import bind_dev_session
from .system_prompt import load_instructions, tools_are_read_only
from .tools import SessionContext, SessionStore, ToolRegistry
from .watcher import ToolSpecWatcher

# The auth runtime is loaded once at import — an unusable configuration
# (oauth2 on stdio, sso_header without a dev user, a bad file…) aborts the
# process before any tool can run, non-zero, with the config error's message.
settings = load_settings()
auth = load_auth_config(settings, transport="stdio")
sessions = SessionStore(settings.session_timeout_ms / 1000)
registry = ToolRegistry(settings)
watcher = ToolSpecWatcher(registry, settings)
# Fan-out for tools/list_changed: every connected MCP session is captured from
# the list/call handlers and notified on a spec change (see make_spec_changed_hook).
broadcaster = McpSessionBroadcaster()
registry.subscribe(make_spec_changed_hook(broadcaster))

# LLM-facing server instructions, delivered to the MCP client in the Initialize
# handshake. Loaded once at import (not hot-reloaded — a change needs a
# restart, unlike SIEBEL_TOOLS_SPEC_PATH). See system_prompt.py for the override
# semantics (SIEBEL_SYSTEM_PROMPT_PATH) and the missing-file fallback.
_INSTRUCTIONS = load_instructions(read_only=tools_are_read_only(registry.list_tools()))


def _process_session() -> SessionContext:
    """The one process-wide session: created on the first tool call for the
    configured development user (stdio is sso_header mode, dev only; in demo
    mode it is a demo session). The store's TTL applies — an expired key
    transparently creates a new session for the same process."""
    return sessions.ensure("stdio", lambda session: bind_dev_session(session, settings, auth))


async def _list_tools(
    ctx: ServerRequestContext[Any], params: PaginatedRequestParams | None
) -> ListToolsResult:
    broadcaster.add(getattr(ctx, "session", None))  # capture for tools/list_changed
    tools = []
    for t in registry.list_tools():
        # The registry serves the final, typed input_schema from the spec JSON
        # (hot-reloaded by mtime) as-is: no session_id injection — a session
        # belongs to this process, and no tool takes a session id.
        annotations = ToolAnnotations.model_validate(t["annotations"]) if t.get("annotations") else None
        tools.append(
            Tool(name=t["name"], description=t["description"], input_schema=t["input_schema"], annotations=annotations)
        )
    return ListToolsResult(tools=tools)


async def _call_tool(
    ctx: ServerRequestContext[Any], params: CallToolRequestParams
) -> CallToolResult:
    broadcaster.add(getattr(ctx, "session", None))  # capture for tools/list_changed
    name = params.name
    args = dict(params.arguments or {})
    result = await registry.call(name, args, _process_session())
    content = result.get("content") or [{"type": "text", "text": str(result)}]
    texts: list[ContentBlock] = [TextContent(type="text", text=c["text"]) for c in content if c.get("type") == "text"]
    return CallToolResult(content=texts, is_error=bool(result.get("isError")))


_mcp = Server(
    "siebel-crm",
    instructions=_INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
)


async def _run() -> None:
    # Start the spec watcher on the server's loop; it reloads the registry when
    # the spec file changes and is cancelled cleanly on shutdown (no task leak).
    watcher.start()
    try:
        async with stdio_server() as (read_stream, write_stream):
            await _mcp.run(
                read_stream,
                write_stream,
                _mcp.create_initialization_options(NotificationOptions(tools_changed=True)),
            )
    finally:
        await watcher.stop()


def main() -> None:
    """Console-script entry point (``mcp-siebel``).

    The configuration is validated at import (module level): an unusable one
    (an oauth2 config on the stdio transport, sso_header without a dev user, a
    bad file…) aborts startup before anything runs, with the config error's
    message.
    """
    asyncio.run(_run())


if __name__ == "__main__":
    main()
