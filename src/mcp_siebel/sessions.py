"""Per-session Siebel clients (framework level).

A session is created by the transport for the resolved caller — no tool
establishes one. This module owns the per-session Siebel client construction
for every mode: the development user's SSO-header client (``sso_header``, dev
only), the per-user bearer client with the session-scoped token provider
(``oauth2``), and the demo session. It is imported by both transports and
imports nothing from ``handlers``; the ``[http]``-gated pieces (``identity``,
``oauth``) are imported lazily so the stdio entry point pulls neither.

The first successful Siebel response of a session marks it
``siebel_confirmed`` (via the client's ``on_success`` hook) — signing in is
the transport's job, confirming Siebel access is the first real call's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .config import AppSettings
from .schema_cache import SchemaCache
from .siebel_client import SiebelClient

if TYPE_CHECKING:
    from .auth_config import AuthRuntime, OAuth2Config
    from .tools import SessionContext


def bind_dev_session(session: SessionContext, settings: AppSettings, auth: AuthRuntime) -> None:
    """``sso_header`` mode (dev only): run the session as the configured
    development user. In demo mode the session is marked demo and gets no
    Siebel client. Idempotent — an already-bound session is left alone."""
    if session.client is not None or session.demo_authenticated:
        return
    login = settings.sso_dev_user or "demo"
    session.username = login
    # identity.py is [http]-gated (starlette types in the Protocol signature);
    # the lazy import keeps the stdio entry point free of it.
    from .identity import CallerIdentity

    session.identity = CallerIdentity(kind="trusted_header", login_hint=login)
    if settings.demo_enabled:
        session.demo_authenticated = True
        return
    sso = auth.config.sso_header
    session.client = _dev_client(settings, sso.header_name if sso is not None else "SBL_USER", login, session)
    session.cache = SchemaCache(session.client)


def _dev_client(settings: AppSettings, header_name: str, login: str, session: SessionContext) -> SiebelClient:
    return SiebelClient(
        base_url=settings.base_url,
        auth_mode="sso",
        sso_header_name=header_name,
        sso_username=login,
        page_size=settings.default_page_size,
        request_timeout_ms=settings.request_timeout_ms,
        max_concurrent_requests=settings.max_concurrent_requests,
        verify_tls=settings.verify_tls,
        ca_bundle=settings.ca_bundle,
        repository_workspace=settings.repository_workspace,
        on_success=lambda: setattr(session, "siebel_confirmed", True),
    )


def bind_oauth2_session(
    session: SessionContext,
    settings: AppSettings,
    oauth2: OAuth2Config,
    client_secret: Any,
) -> None:
    """``oauth2`` mode: the per-user bearer client. The session-scoped token
    provider holds the exchanged Siebel tokens (and their cache), so they live
    and die with this session. Idempotent."""
    if session.client is not None:
        return
    # oauth.py is [http]-gated (PyJWT); the lazy import keeps the stdio entry
    # point free of it.
    from .oauth import UserTokenProvider

    provider = UserTokenProvider(
        oauth2,
        client_secret=client_secret.get_secret_value() if client_secret else "",
        verify=settings.ca_bundle or settings.verify_tls,
        timeout=settings.request_timeout_ms / 1000,
        clock_skew=oauth2.inbound.clock_skew_seconds,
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
