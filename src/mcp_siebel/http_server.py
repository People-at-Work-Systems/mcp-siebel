"""mcp-siebel HTTP server — mode-dependent transports over one registry.

Imported only when the ``http`` extra is installed (``pip install
mcp-siebel[http]``); the stdio entry point (``mcp-siebel``) never imports it.

Two Siebel-side auth modes (``SIEBEL_AUTH_CONFIG``, see ``auth_config.py``):

* ``sso_header`` (dev) — the 0.2.2 surface, unchanged: legacy MCP SSE at
  ``/sse`` + ``/messages/``, REST (``/tools``, ``/sessions``, ``/tools/{name}``,
  ``/mcp/tools``, ``/mcp/call/{name}``, ``/tools/events``) guarded by
  ``MCP_API_TOKEN``, sessions created by the ``authenticate`` tool with the
  caller-supplied username, ``session_id`` passed back to the client.
* ``oauth2`` — the production surface behind the organization's OAuth edge:
  every protected path requires the user's verified access token (edge-forwarded
  in ``Authorization`` or a configured header). MCP clients use the Streamable
  HTTP transport at ``/mcp`` (transport sessions bound to the principal; a
  foreign principal with a known ``Mcp-Session-Id`` gets 404). The REST surface
  keeps its exact 0.2.2 request/response shape (the host-application contract) with
  the same token verification replacing the API token: ``POST
  /tools/{session_tool}`` with empty arguments creates a session bound to the
  token's principal and returns ``session_id`` as before; follow-up calls run
  only when the presented token belongs to the same principal. The legacy SSE
  transport is NOT served in this mode. RFC 9728 protected-resource metadata is
  published unless the edge handles MCP authorization itself.

No login, redirect, callback or client-registration endpoint exists in either
mode — the edge (or a host application acting as one) authenticates the
person; mcp-siebel verifies what arrives and carries it to Siebel.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from mcp.server import NotificationOptions, Server, ServerRequestContext
from mcp.server.auth.middleware.bearer_auth import (
    AuthenticatedUser,
    BearerAuthBackend,
    RequireAuthMiddleware,
)
from mcp.server.auth.provider import principal_components
from mcp.server.auth.routes import build_resource_metadata_url, create_protected_resource_routes
from mcp.server.sse import SseServerTransport
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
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
from prometheus_fastapi_instrumentator import Instrumentator
from pydantic import AnyHttpUrl, BaseModel, Field
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.routing import Route

from . import __version__
from .auth_config import AuthConfigError, load_auth_config
from .config import load_settings
from .context import CorrelationMiddleware, session_id_var, turn_id_var
from .identity import CallerIdentity, IdentityRejectedError, build_identity_resolver
from .notifications import McpSessionBroadcaster, SseSubscribers, make_spec_changed_hook, sse_events_stream
from .oauth import EdgeTokenVerifier, UserTokenProvider, request_token_var
from .schema_cache import SchemaCache
from .siebel_client import SiebelClient
from .system_prompt import load_instructions, tools_are_read_only
from .tools import SessionContext, SessionStore, ToolRegistry
from .watcher import ToolSpecWatcher


class _AccessLogFilter(logging.Filter):
    """Silence uvicorn access-log noise from health/metrics probes."""

    _SILENCED_PATHS = frozenset({"/health", "/metrics"})

    def filter(self, record: logging.LogRecord) -> bool:
        if not record.args or len(record.args) < 3:
            return True
        # record.args is a tuple at runtime (uvicorn access-log positional args);
        # the logging stub types it as Mapping, so index with int needs ignoring.
        path = str(record.args[2]).split("?", 1)[0]  # type: ignore[index]
        return path not in self._SILENCED_PATHS


logging.getLogger("uvicorn.access").addFilter(_AccessLogFilter())


class _JsonFormatter(logging.Formatter):
    """Render every log record as a single JSON line for Loki/Grafana."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self._service,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if session_id_var.get():
            payload["session_id"] = session_id_var.get()
        if turn_id_var.get():
            payload["turn_id"] = turn_id_var.get()
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def _use_json_logging(service: str) -> None:
    formatter = _JsonFormatter(service)
    for logger_name in (None, "uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(logger_name).handlers:
            handler.setFormatter(formatter)


_use_json_logging("mcp-siebel")

log = logging.getLogger("mcp-siebel")

settings = load_settings()
# Loaded once at import; _http_entry pre-validates so an unusable config
# surfaces as a clean message, and any drift between the two loads aborts here.
auth = load_auth_config(settings, transport="http")
_IS_OAUTH2 = auth.config.mode == "oauth2"
if not _IS_OAUTH2 and not settings.api_token:
    log.warning("MCP_API_TOKEN not set — HTTP/SSE server is unauthenticated.")
sessions = SessionStore(settings.session_timeout_ms / 1000)
registry = ToolRegistry(settings, auth_mode=auth.config.mode)
# Spec watcher: started on app startup, stopped on shutdown (see _lifespan).
watcher = ToolSpecWatcher(registry, settings)
# Spec-change fan-out: MCP sessions get tools/list_changed; REST /tools/events
# SSE clients get a tools_changed event with the new spec_version.
broadcaster = McpSessionBroadcaster()
sse_subs = SseSubscribers()
registry.subscribe(make_spec_changed_hook(broadcaster, sse_subs))
started_at = time.monotonic()


# ---------------------------------------------------------------------------
# oauth2 wiring — built only in oauth2 mode (the [http]-gated SDK auth pieces)
# ---------------------------------------------------------------------------

_oauth2 = auth.config.oauth2 if _IS_OAUTH2 else None
_verifier: EdgeTokenVerifier | None = None
_identity_resolver: Any = None
_streamable_manager: StreamableHTTPSessionManager | None = None
# (client_id, iss, sub, mcp-session-id) -> SessionStore id. Transport sessions
# of the Streamable HTTP path; the SDK manager itself rejects a foreign
# principal on a known Mcp-Session-Id (404) — this map follows the same key.
_streamable_sessions: dict[tuple[str | None, str | None, str | None, str], str] = {}

if _IS_OAUTH2 and _oauth2 is not None:
    try:
        _identity_resolver = build_identity_resolver(auth)
    except ValueError as exc:
        raise AuthConfigError(f"identity resolver error: {exc}") from exc
    _verifier = EdgeTokenVerifier(
        _oauth2,
        verify=settings.ca_bundle or settings.verify_tls,
        timeout=settings.request_timeout_ms / 1000,
    )


# ---------------------------------------------------------------------------
# Legacy MCP SSE transport — sso_header mode only (never served in oauth2)
# ---------------------------------------------------------------------------

_sse = SseServerTransport("/messages/") if not _IS_OAUTH2 else None


async def _list_tools(
    ctx: ServerRequestContext[Any], params: PaginatedRequestParams | None
) -> ListToolsResult:
    broadcaster.add(getattr(ctx, "session", None))  # capture for tools/list_changed
    return ListToolsResult(
        tools=[
            # Tool(name=t["name"], description=t["description"], input_schema=t["input_schema"])
            Tool(
                name=t["name"],
                description=t["description"],
                input_schema=t["input_schema"],
                annotations=ToolAnnotations.model_validate(t["annotations"]) if t.get("annotations") else None,
            )
            for t in registry.list_tools()
        ]
    )


def _request_access_token(request: Any) -> Any:
    """The verified AccessToken the authentication middleware put on the request."""
    user = getattr(request, "scope", {}).get("user") if request is not None else None
    return getattr(user, "access_token", None)


async def _call_tool(
    ctx: ServerRequestContext[Any], params: CallToolRequestParams
) -> CallToolResult:
    broadcaster.add(getattr(ctx, "session", None))  # capture for tools/list_changed
    name = params.name
    args = dict(params.arguments or {})

    if _IS_OAUTH2:
        return await _call_tool_oauth2(ctx, name, args)
    session_id = args.pop("session_id", None)
    session = sessions.get(session_id)
    if name == registry.session_tool_name:
        session = sessions.create()
    result = await registry.call(name, args, session)
    if name == registry.session_tool_name and session is not None:
        result = {**result, "session_id": session.session_id}
    content = result.get("content") or [{"type": "text", "text": str(result)}]
    texts: list[ContentBlock] = [TextContent(type="text", text=c["text"]) for c in content if c.get("type") == "text"]
    return CallToolResult(content=texts, is_error=bool(result.get("isError")))


async def _call_tool_oauth2(ctx: ServerRequestContext[Any], name: str, args: dict[str, Any]) -> CallToolResult:
    """Streamable HTTP dispatch: identity from the request's verified token.

    The token travels per message via ``ctx.request`` (never a session-start
    contextvar), so a token refresh leads to a fresh downstream exchange on the
    next call. The session is bound to the principal; other tools work without
    a prior session-tool call.
    """
    request = getattr(ctx, "request", None)
    if request is None:
        return CallToolResult(
            content=[TextContent(type="text", text="No verified access token on this request.")],
            is_error=True,
        )
    try:
        identity: CallerIdentity = await _identity_resolver.resolve(request)
    except IdentityRejectedError:
        return CallToolResult(
            content=[TextContent(type="text", text="Caller identity could not be verified.")],
            is_error=True,
        )
    mcp_session_id = request.headers.get("mcp-session-id")
    principal = principal_components(_request_access_token(request))
    session = _streamable_session_for(principal, mcp_session_id, identity)
    token = request_token_var.set(_request_access_token(request))
    try:
        result = await registry.call(name, args, session)
    finally:
        request_token_var.reset(token)
    content = result.get("content") or [{"type": "text", "text": str(result)}]
    texts: list[ContentBlock] = [TextContent(type="text", text=c["text"]) for c in content if c.get("type") == "text"]
    return CallToolResult(content=texts, is_error=bool(result.get("isError")))


def _streamable_session_for(
    principal: tuple[str | None, str | None, str | None],
    mcp_session_id: str | None,
    identity: CallerIdentity,
) -> SessionContext:
    """Get or create the session bound to (principal, Mcp-Session-Id).

    A user change is a new principal — a different key, hence a new session
    (and the SDK manager has already answered 404 at the transport level when
    the credential does not match the session's owner).
    """
    key = (*principal, mcp_session_id or "")
    existing_id = _streamable_sessions.get(key)
    if existing_id is not None:
        session = sessions.get(existing_id)
        if session is not None:
            return session
    session = sessions.create()
    session.identity = identity
    _ensure_session_client(session)
    _streamable_sessions[key] = session.session_id
    return session


def _ensure_session_client(session: SessionContext) -> None:
    """Bind the per-user Siebel client at the first tool call.

    Bearer mode with a session-scoped token provider: the exchanged Siebel
    tokens (and their cache) live and die with this session. The first
    successful Siebel response marks the session ``siebel_confirmed`` via the
    client's on_success hook.
    """
    if session.client is not None or _oauth2 is None:
        return
    provider = UserTokenProvider(
        _oauth2,
        client_secret=auth.client_secret.get_secret_value() if auth.client_secret else "",
        verify=settings.ca_bundle or settings.verify_tls,
        timeout=settings.request_timeout_ms / 1000,
        clock_skew=_oauth2.inbound.clock_skew_seconds,
    )
    session.client = SiebelClient(
        base_url=settings.base_url,
        auth_mode="bearer",
        token_provider=provider,
        page_size=settings.default_page_size,
        request_timeout_ms=settings.request_timeout_ms,
        max_concurrent_requests=settings.max_concurrent_requests,
        verify_tls=settings.verify_tls,
        ca_bundle=settings.ca_bundle,
        repository_workspace=settings.repository_workspace,
        on_success=lambda: setattr(session, "siebel_confirmed", True),
    )
    session.cache = SchemaCache(session.client)


# LLM-facing server instructions, delivered in the Initialize handshake —
# the oauth2 variant mentions no credentials and no session id.
# _INSTRUCTIONS = load_instructions(registry.session_tool_name, auth.config.mode)
_INSTRUCTIONS = load_instructions(
    registry.session_tool_name, auth.config.mode, read_only=tools_are_read_only(registry.list_tools())
)

_mcp = Server("siebel-crm", instructions=_INSTRUCTIONS, on_list_tools=_list_tools, on_call_tool=_call_tool)


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # Start the spec watcher on the server's loop; stop it cleanly on shutdown
    # so no asyncio task leaks (and tests see no dangling-task warnings).
    watcher.start()
    try:
        if _streamable_manager is not None:
            # The streamable session manager owns its task group and lifespan;
            # it must run for the whole app lifetime and cannot be reused.
            async with _streamable_manager.run():
                yield
        else:
            yield
    finally:
        await watcher.stop()


app = FastAPI(
    title="MCP Siebel",
    description="MCP-style tool server for Oracle Siebel 26.2+",
    version=__version__,
    lifespan=_lifespan,
)

Instrumentator().instrument(app).expose(app)
app.add_middleware(CorrelationMiddleware)


if not _IS_OAUTH2:

    @app.middleware("http")
    async def _guard_sse_transport(request: Request, call_next):  # type: ignore[no-untyped-def]
        """Enforce the API token on the MCP SSE transport endpoints. ``/sse`` also
        carries the ``require_api_token`` route dependency, but ``/messages/`` is a
        mounted Starlette sub-app (``SseServerTransport.handle_post_message``) that
        can't take FastAPI route dependencies, so the token is enforced here for any
        path starting with ``/sse`` or ``/messages/``. Returns 401 directly on
        mismatch (raising HTTPException inside middleware would surface as 500)."""
        path = request.url.path
        if path == "/sse" or path.startswith("/messages/"):
            try:
                _check_api_token(request.headers.get("authorization"))
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return await call_next(request)


# ---------------------------------------------------------------------------
# Guards: the API token (sso_header) or the verified access token (oauth2)
# ---------------------------------------------------------------------------


class SessionCreateRequest(BaseModel):
    username: str | None = None
    password: str | None = None


class SessionCreateResponse(BaseModel):
    session_id: str
    result: dict[str, Any]


class ToolCallRequest(BaseModel):
    session_id: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)


def _check_api_token(authorization: str | None) -> None:
    """Shared body of the API-token guard. No-op when no token is configured
    (server is intentionally open); otherwise require ``Authorization: Bearer
    <token>``. Raises HTTPException(401) on mismatch."""
    if not settings.api_token:
        return
    if authorization != f"Bearer {settings.api_token}":
        raise HTTPException(status_code=401, detail="Unauthorized")


async def require_api_token(authorization: str | None = Header(default=None)) -> None:
    _check_api_token(authorization)


def _challenge_headers() -> dict[str, str]:
    if _oauth2 is not None and _oauth2.inbound.publish_resource_metadata:
        url = build_resource_metadata_url(AnyHttpUrl(_oauth2.inbound.audience))
        return {"WWW-Authenticate": f'Bearer resource_metadata="{url}"'}
    return {"WWW-Authenticate": "Bearer"}


async def require_verified_token(request: Request) -> CallerIdentity:
    """The oauth2 guard for the REST surface: the same verification ``/mcp``
    uses — token from the configured header, ``EdgeTokenVerifier`` checks,
    required scopes — with the resolved identity returned to the handler.
    ``MCP_API_TOKEN`` alone never passes here. The verified token is also
    bound into the request context for the downstream exchange."""
    inbound = _oauth2.inbound if _oauth2 is not None else None
    assert inbound is not None  # this dependency is only registered in oauth2 mode
    if (inbound.token_header or "Authorization").lower() == "authorization":
        header_value = request.headers.get("authorization", "")
        token = header_value[7:] if header_value.lower().startswith("bearer ") else ""
    else:
        token = request.headers.get(inbound.token_header, "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Unauthorized", headers=_challenge_headers())
    access = await _verifier.verify_token(token) if _verifier is not None else None
    if access is None:
        raise HTTPException(status_code=401, detail="Unauthorized", headers=_challenge_headers())
    missing = [s for s in inbound.required_scopes if s not in access.scopes]
    if missing:
        raise HTTPException(
            status_code=403, detail=f"Required scope: {missing[0]}", headers=_challenge_headers()
        )
    request.scope["user"] = AuthenticatedUser(access)
    request_token_var.set(access)
    try:
        identity = await _identity_resolver.resolve(request)
    except IdentityRejectedError as exc:
        raise HTTPException(status_code=401, detail="Unauthorized", headers=_challenge_headers()) from exc
    request.state.identity = identity
    return identity


# The single guard every protected REST route carries in the active mode. The
# oauth2 guard also leaves the resolved identity on request.state for handlers.
_REST_GUARD: Any = Depends(require_verified_token) if _IS_OAUTH2 else Depends(require_api_token)


def _request_identity(request: Request) -> CallerIdentity | None:
    """The identity the oauth2 guard resolved for this request (None in
    sso_header mode — the 0.2.2 flow has no request-level identity)."""
    return getattr(request.state, "identity", None) if _IS_OAUTH2 else None


# ---------------------------------------------------------------------------
# Operational endpoints
# ---------------------------------------------------------------------------


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _health_detail_allowed(request: Request) -> bool:
    """Whether /health may show its detail (auth mode, environment, sessions,
    spec path). /health needs no token, and behind a public edge the detail
    tells anyone how the server is set up. ``health_detail=private`` (the
    default) shows it only to a loopback caller or one presenting the
    MCP_API_TOKEN; ``public`` restores the 0.2.3 behaviour."""
    if settings.health_detail == "public":
        return True
    if request.client is not None and request.client.host in _LOOPBACK_HOSTS:
        return True
    token = settings.api_token
    return bool(token) and request.headers.get("authorization") == f"Bearer {token}"


@app.get("/health")
# async def health() -> dict[str, Any]:
async def health(request: Request) -> dict[str, Any]:
    if not _health_detail_allowed(request):
        return {"status": "ok"}
    return {
        "status": "ok",
        "mode": settings.mcp_mode,
        "auth_mode": auth.config.mode,
        "environment": auth.config.environment,
        "uptime": int(time.monotonic() - started_at),
        "sessions": sessions.count(),
        **registry.health_status(),
    }


@app.get("/sessions/{session_id}", dependencies=[_REST_GUARD])
async def get_session(session_id: str, request: Request) -> dict[str, Any]:
    """Return the session's state for its owner, 404 otherwise.

    In oauth2 mode a session id alone grants nothing: the request's verified
    principal must own the session, and a foreign owner gets the same 404 as a
    missing session (no existence or identity disclosure). The response carries
    no credentials, no token and no technical login."""
    session = sessions.get(session_id)
    if session is None or not (session.client or session.demo_authenticated):
        raise HTTPException(status_code=404, detail="Session not found or not authenticated")
    identity = _request_identity(request)
    if _IS_OAUTH2:
        assert identity is not None
        owner = session.identity.principal() if session.identity is not None else None
        if owner != identity.principal():
            raise HTTPException(status_code=404, detail="Session not found or not authenticated")
        return {"session_id": session_id, "authenticated": True, "siebel_confirmed": session.siebel_confirmed}
    return {"session_id": session_id, "username": session.username}


@app.get("/tools", dependencies=[_REST_GUARD])
async def list_tools(request: Request) -> Response:
    """The exposed tool list, ETagged with the spec_version. If-None-Match that
    matches the current version -> 304. The body carries spec_version too."""
    snap = registry.snapshot()
    etag = f'"{snap.spec_version}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(
        content={"tools": snap.exposed_tools, "spec_version": snap.spec_version},
        headers={"ETag": etag},
    )


@app.get("/mcp/tools", dependencies=[_REST_GUARD])
async def list_mcp_tools(request: Request) -> Response:
    return await list_tools(request)


@app.get("/tools/events", dependencies=[_REST_GUARD])
async def tools_events() -> StreamingResponse:
    """SSE stream of tools_changed events (one per real spec change, with the
    new spec_version) plus a periodic keepalive. Same guard as GET /tools."""
    return StreamingResponse(
        sse_events_stream(registry, sse_subs),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# REST tool surface (host-application contract — request/response shape unchanged)
# ---------------------------------------------------------------------------


def _owner_mismatch(session: SessionContext, identity: CallerIdentity) -> bool:
    owner = session.identity.principal() if session.identity is not None else None
    return owner != identity.principal()


@app.post("/sessions", dependencies=[_REST_GUARD])
async def create_session(request: SessionCreateRequest, raw_request: Request) -> SessionCreateResponse:
    identity = _request_identity(raw_request)
    if _IS_OAUTH2:
        # Identity comes from the verified token — never from arguments. A
        # username/password body is rejected outright (the registry's forced
        # empty schema rejects them for /tools/{name} too).
        assert identity is not None
        if request.username or request.password:
            raise HTTPException(status_code=422, detail="username/password are not accepted in oauth2 mode")
        session = sessions.create()
        session.identity = identity
        _ensure_session_client(session)
        result = await registry.call(registry.session_tool_name, {}, session)
        return SessionCreateResponse(session_id=session.session_id, result=result)
    if request.username is None:
        # 0.2.2 shape: the body must carry a username.
        raise HTTPException(status_code=422, detail="username is required")
    session = sessions.create()
    result = await registry.call(
        registry.session_tool_name,
        {"username": request.username, "password": request.password},
        session,
    )
    return SessionCreateResponse(session_id=session.session_id, result=result)


@app.post("/tools/{tool_name}", dependencies=[_REST_GUARD])
async def call_tool(tool_name: str, request: ToolCallRequest, raw_request: Request) -> dict[str, Any]:
    identity = _request_identity(raw_request)
    if _IS_OAUTH2:
        assert identity is not None
        session = sessions.get(request.session_id)
        # A session id alone grants nothing: a known id owned by another
        # principal answers exactly like an unknown one.
        if session is not None and _owner_mismatch(session, identity):
            session = None
        if tool_name == registry.session_tool_name:
            session = sessions.create()
            session.identity = identity
            _ensure_session_client(session)
        elif session is not None:
            _ensure_session_client(session)
        result = await registry.call(tool_name, request.arguments, session)
        if tool_name == registry.session_tool_name and session is not None:
            result = {**result, "session_id": session.session_id}
        return result
    session = sessions.get(request.session_id)
    if tool_name == registry.session_tool_name:
        session = sessions.create()
    result = await registry.call(tool_name, request.arguments, session)
    if tool_name == registry.session_tool_name and session is not None:
        result = {**result, "session_id": session.session_id}
    return result


@app.post("/mcp/call/{tool_name}", dependencies=[_REST_GUARD])
async def call_mcp_tool(tool_name: str, request: ToolCallRequest, raw_request: Request) -> dict[str, Any]:
    return await call_tool(tool_name, request, raw_request)


# ---------------------------------------------------------------------------
# Transports: legacy SSE (sso_header) / Streamable HTTP (oauth2)
# ---------------------------------------------------------------------------

if not _IS_OAUTH2:

    @app.get("/sse", dependencies=[_REST_GUARD])
    async def sse_endpoint(request: Request) -> None:
        assert _sse is not None
        async with _sse.connect_sse(request.scope, request.receive, request._send) as streams:
            await _mcp.run(
                streams[0],
                streams[1],
                _mcp.create_initialization_options(NotificationOptions(tools_changed=True)),
            )

    assert _sse is not None  # narrowed: this branch only runs in sso_header mode
    app.mount("/messages/", app=_sse.handle_post_message)

else:
    # Streamable HTTP at /mcp, behind the SDK's bearer verification chain:
    # AuthenticationMiddleware(BearerAuthBackend) → RequireAuthMiddleware →
    # session manager (transport sessions bound to the principal; a foreign
    # principal with a known Mcp-Session-Id answers 404).
    assert _oauth2 is not None and _verifier is not None
    _streamable_manager = StreamableHTTPSessionManager(app=_mcp, json_response=False)

    async def _mcp_transport(scope: dict, receive, send) -> None:  # type: ignore[no-untyped-def]
        assert _streamable_manager is not None
        mcp_session_id = None
        for key, value in scope.get("headers", []):
            if key == b"mcp-session-id":
                mcp_session_id = value.decode("latin-1")
                break
        await _streamable_manager.handle_request(scope, receive, send)
        # A terminated transport session (DELETE) releases its per-user state
        # immediately: Siebel client, schema cache and the session-scoped token
        # cache (all held by the SessionContext) become collectable.
        if scope.get("method") == "DELETE" and mcp_session_id is not None:
            user = scope.get("user")
            access = getattr(user, "access_token", None)
            if access is not None:
                key = (*principal_components(access), mcp_session_id)
                sid = _streamable_sessions.pop(key, None)
                if sid is not None:
                    sessions.discard(sid)

    _auth_chain = RequireAuthMiddleware(
        _mcp_transport,
        required_scopes=list(_oauth2.inbound.required_scopes),
        resource_metadata_url=build_resource_metadata_url(AnyHttpUrl(_oauth2.inbound.audience))
        if _oauth2.inbound.publish_resource_metadata
        else None,
    )
    _bearer_chain = AuthenticationMiddleware(
        _auth_chain,
        backend=BearerAuthBackend(_verifier, resource_server_url=AnyHttpUrl(_oauth2.inbound.audience)),
    )
    app.router.routes.append(Route("/mcp", endpoint=_bearer_chain, methods=["GET", "POST", "DELETE"]))

    if _oauth2.inbound.publish_resource_metadata:
        # RFC 9728: where the edge passes MCP discovery through, the client can
        # find this server's token requirements. An edge that handles MCP
        # authorization itself turns this off (publish_resource_metadata=false).
        for route in create_protected_resource_routes(
            resource_url=AnyHttpUrl(_oauth2.inbound.audience),
            authorization_servers=[AnyHttpUrl(_oauth2.issuer)],
            scopes_supported=list(_oauth2.inbound.required_scopes) or None,
        ):
            app.router.routes.append(route)
