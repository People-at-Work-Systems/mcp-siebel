"""Session-establishment handler: ``authenticate``.

Mode-aware (the mode reaches this handler via ``ctx.auth_mode``, set by the
transport from the auth config):

* ``sso_header`` (dev only) — the 0.2.2 flow: the caller supplies a username,
  the server builds the trusted-header Siebel client for it and (in
  standalone) probes Siebel. The password is only checked for presence — it
  is never verified against Siebel — which is exactly why this mode is
  documented as non-production. The session's identity is labelled
  ``trusted_header``.
* ``oauth2`` — no arguments (the registry forces an empty schema), no client
  here, no probe: the identity was verified by the transport before dispatch
  and is bound to the session. The handler only reports status — whether a
  Siebel call of this session has already succeeded (``siebel_confirmed``)
  and the displayed login. Confirming Siebel access is the job of the first
  real tool call, and no specific business object may become a login
  prerequisite.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from ..common import _error, _text
from ..config import AppSettings
from ..schema_cache import SchemaCache
from ..siebel_client import SiebelClient, SiebelError

if TYPE_CHECKING:
    from ..tools import ToolContext

log = logging.getLogger("mcp-siebel")


async def _authenticate(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    session = ctx.session
    if session is None:
        return _error("No session was provided.")

    if ctx.auth_mode == "oauth2":
        return _status(session)

    # Belt-and-braces against session hijack via rebind: the transports always
    # create a fresh session for the session tool, so this session should be
    # brand-new (no client yet). If an already-authenticated session reaches
    # here, refuse to rebind it to a different identity — the caller must start
    # a new session instead.
    if session.client is not None:
        return _error("Session is already authenticated; start a new session instead.")
    username = str(args.get("username") or "")
    password = args.get("password")
    if not username:
        return _error("Authentication failed: username is required.")
    if ctx.settings.demo_enabled:
        session.username = username
        session.demo_authenticated = True
        _stamp_trusted_header_identity(session, username)
        return _text(f"Demo mode active for {username}. All data shown is sample data.")
    if ctx.settings.mcp_mode == "standalone" and not password:
        return _error("Authentication failed: password is required in standalone mode.")

    # The persistent client is always the SSO (header-based) client — every
    # subsequent data call authenticates via the SSO header, not the password —
    # so the SSO path is what actually determines whether data calls will work.
    client = _sso_client(ctx.settings, username)

    if ctx.settings.mcp_mode == "standalone":
        # Probe the SSO identity with a real data query and treat ANY failure as
        # auth failure. The catalogue (/data/describe) is guest-accessible on
        # some Siebel instances and can't validate the identity — a bogus header
        # still gets a 200 there — so we query the configured probe BO/BC: a 200
        # means the SSO header is trusted, any error means it isn't. (The old
        # Basic probe would "proceed anyway" on a 500 and report a false
        # "Authenticated".)
        try:
            await client.query(
                ctx.settings.probe_business_object,
                ctx.settings.probe_business_component,
                page_size=1,
            )
        except SiebelError as exc:
            log.warning(
                "SSO probe failed for '%s' (BO/BC %s/%s): HTTP %s — %s",
                username,
                ctx.settings.probe_business_object,
                ctx.settings.probe_business_component,
                exc.status_code,
                exc.response_body[:200] if exc.response_body else "",
            )
            return _error(f"Authentication failed: could not establish a Siebel session for '{username}'.")
        except Exception as exc:  # noqa: BLE001 — transport errors aren't SiebelError
            log.warning("SSO probe error for '%s': %s", username, exc)
            return _error(f"Authentication failed: could not reach Siebel for '{username}'.")

    session.username = username
    session.client = client
    session.cache = SchemaCache(client)
    session.siebel_confirmed = True  # the probe was a successful Siebel read
    _stamp_trusted_header_identity(session, username)
    return _text(f"Authenticated as {username}. You can now use all Siebel tools.")


def _status(session: Any) -> dict[str, Any]:
    """oauth2 mode: report the sign-in state. No credentials involved.

    A valid identity with no right for a given tool is not a sign-in failure,
    and an empty visibility is a valid business result — so ``unconfirmed``
    only reports that no Siebel call has answered this session yet, never as a
    failed sign-in.
    """
    identity = session.identity
    login = identity.login_hint if identity is not None else None
    who = f" as `{login}`" if login else ""
    if session.siebel_confirmed:
        return _text(f"Signed in{who}. Siebel has confirmed the session identity.")
    return _text(
        f"Signed in{who}. Siebel access is not yet confirmed — it is established by the first "
        "successful Siebel tool call, which runs with this user's visibility and permissions."
    )


def _stamp_trusted_header_identity(session: Any, username: str) -> None:
    # Imported lazily: identity.py is framework-level, but the lazy import keeps
    # the handler module's import graph minimal (and avoids any cycle at
    # handler-import time, since framework code must never import handlers).
    from ..identity import CallerIdentity

    session.identity = CallerIdentity(kind="trusted_header", login_hint=username)


def _sso_client(settings: AppSettings, username: str) -> SiebelClient:
    return SiebelClient(
        base_url=settings.base_url,
        auth_mode="sso",
        sso_header_name=settings.sso_header,
        sso_username=username,
        page_size=settings.default_page_size,
        request_timeout_ms=settings.request_timeout_ms,
        max_concurrent_requests=settings.max_concurrent_requests,
        verify_tls=settings.verify_tls,
        ca_bundle=settings.ca_bundle,
        repository_workspace=settings.repository_workspace,
    )
