"""Inbound identity — resolving who calls this server.

One narrow ``IdentityResolver`` interface resolves the caller of each request
to a ``CallerIdentity`` or rejects it (``IdentityRejectedError``). Built-in resolvers:

* ``JwtResolver`` (mode ``oauth2``) — maps the access token the authentication
  middleware already verified (scope ``["user"]``) to a ``CallerIdentity``.
  In ``oauth2`` mode every protected path runs token verification before any
  resolver, so a host-supplied resolver (``identity.resolver``) can only remap
  claims — it can never bypass verification.
* ``EdgeHeaderResolver`` (mode ``sso_header``, ``dev`` only) — the username a
  dev edge set after verifying the person.
* ``ToolArgumentResolver`` (mode ``sso_header``) — the 0.2.2 flow: the username
  argument of the session tool, resolved at session creation, not per request.

A ``trusted_header`` identity is exactly that: a header this deployment chose
to trust. It is labelled as such wherever it surfaces (e.g. the responsibility
lookup marks it ``identity_kind: "trusted_header"``) and is never treated as a
verified human identity.

This module is framework-level and imports nothing beyond stdlib + the starlette
types used in the Protocol signature (imported by ``http_server.py`` only, never
by the stdio entry point).
"""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from starlette.requests import Request

log = logging.getLogger("mcp-siebel")

# What kind of identity a CallerIdentity carries. ``human``: a verified OAuth2
# access token (mode oauth2). ``trusted_header``: a username this deployment
# trusts without IdP verification (mode sso_header, dev only).
IdentityKind = Literal["human", "trusted_header"]


class IdentityRejectedError(Exception):
    """The caller's identity could not be resolved or verified.

    The message is safe to surface (never contains a token or a claim value).
    """


@dataclass(frozen=True)
class CallerIdentity:
    """The resolved caller of a request.

    For ``kind == "human"`` the triple ``(client_id, issuer, subject)`` is the
    principal — the same components the MCP SDK's session manager binds
    transport sessions to. ``login_hint`` (from ``identity.login_claim``) is
    for display and self-lookup only; which Siebel user acts is decided by
    Siebel from the introspected token, never by this hint.
    """

    kind: IdentityKind
    subject: str | None = None
    issuer: str | None = None
    client_id: str | None = None
    login_hint: str | None = None

    def principal(self) -> tuple[str | None, str | None, str | None]:
        """The ``(client_id, issuer, subject)`` principal — the identity a
        session is bound to and compared against."""
        return (self.client_id, self.issuer, self.subject)


@runtime_checkable
class IdentityResolver(Protocol):
    """Resolve the caller of ``request`` or raise ``IdentityRejected``."""

    async def resolve(self, request: Request) -> CallerIdentity: ...


class JwtResolver:
    """Map a verified access token to a human ``CallerIdentity``.

    Expects the token in ``request.scope["user"].access_token`` — set by the
    starlette ``AuthenticationMiddleware``/``BearerAuthBackend`` chain on the
    ``/mcp`` path and by the REST token dependency elsewhere. ``resolve_token``
    is the pure claim-mapping half, reusable where the ``AccessToken`` is
    already in hand.
    """

    def __init__(self, login_claim: str) -> None:
        self._login_claim = login_claim

    async def resolve(self, request: Request) -> CallerIdentity:
        user = request.scope.get("user")
        access = getattr(user, "access_token", None)
        if access is None:
            raise IdentityRejectedError("No verified access token on the request.")
        return self.resolve_token(access)

    def resolve_token(self, access: Any) -> CallerIdentity:
        claims = getattr(access, "claims", None) or {}
        issuer = claims.get("iss")
        subject = getattr(access, "subject", None)
        if not subject:
            raise IdentityRejectedError("The verified token has no subject.")
        login_hint = claims.get(self._login_claim)
        return CallerIdentity(
            kind="human",
            subject=str(subject),
            issuer=str(issuer) if issuer is not None else None,
            client_id=str(getattr(access, "client_id", "") or "") or None,
            login_hint=str(login_hint) if login_hint else None,
        )


class EdgeHeaderResolver:
    """The username a dev edge set after verifying the person (sso_header mode).

    Only reachable in ``dev``: the auth config refuses ``sso_header`` in
    ``prod`` at startup, and this resolver is only built for
    ``user_source == "edge_header"``.
    """

    def __init__(self, header_name: str) -> None:
        self._header_name = header_name

    async def resolve(self, request: Request) -> CallerIdentity:
        value = request.headers.get(self._header_name, "").strip()
        if not value:
            raise IdentityRejectedError(f"Trusted header '{self._header_name}' is not present.")
        return CallerIdentity(kind="trusted_header", login_hint=value)


class ToolArgumentResolver:
    """The 0.2.2 flow (sso_header mode): the username argument of the session
    tool, resolved at session creation rather than per request."""

    def resolve_arguments(self, args: dict[str, Any]) -> CallerIdentity:
        username = str(args.get("username") or "").strip()
        if not username:
            raise IdentityRejectedError("username is required.")
        return CallerIdentity(kind="trusted_header", login_hint=username)


def _load_host_resolver(reference: str) -> IdentityResolver:
    """Resolve an ``identity.resolver`` ``"module:attr"`` reference."""
    module_path, _, attr = reference.partition(":")
    if not module_path or not attr:
        raise ValueError(f"identity.resolver must be 'module:attr', got {reference!r}")
    try:
        module = importlib.import_module(module_path)
        resolver = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        raise ValueError(f"identity.resolver {reference!r} could not be imported: {exc}") from exc
    if not callable(getattr(resolver, "resolve", None)):
        raise ValueError(f"identity.resolver {reference!r} has no async resolve(request) method")
    return resolver  # type: ignore[no-any-return]


def build_identity_resolver(runtime: Any) -> IdentityResolver | None:
    """The built-in resolver for the loaded auth config, or a host-supplied one.

    Returns ``None`` when no per-request resolution is needed (sso_header mode
    with ``user_source == "authenticate_tool"`` — the 0.2.2 flow, where the
    identity arrives as a session-tool argument instead). Raises ``ValueError``
    for an unusable ``identity.resolver`` reference — a startup failure, not a
    silent fallback.
    """
    config = runtime.config
    if config.mode == "oauth2":
        oauth2 = config.oauth2
        assert oauth2 is not None  # guarded by the AuthConfig model validator
        if oauth2.identity.resolver:
            return _load_host_resolver(oauth2.identity.resolver)
        return JwtResolver(oauth2.identity.login_claim)
    sso = config.sso_header
    if sso is not None and sso.user_source == "edge_header":
        return EdgeHeaderResolver(sso.edge_header_name or "")
    return None
