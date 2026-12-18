"""The FastAPI application factory.

The harness is a backend-for-frontend: all security logic — OIDC sign-in,
sessions, tokens, and later the LLM, MCP and guardrails — lives here; the
Next.js UI is a static export served by this app on the same origin. WP3:
the sign-in (``/auth``), ``/api/me`` and the static UI mount. The chat and
streaming API follow in WP4, the admin audit view in WP6.
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import router as api_router
from .auth import AuthService
from .auth import router as auth_router
from .auth.oidc import OidcClient
from .config import HarnessSettings
from .crypto import TokenCipher
from .store import SessionStore, Store


def create_app(
    settings: HarnessSettings | None = None,
    *,
    idp_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the harness app. Without OIDC settings (the skeleton, most unit
    tests) the app serves ``/health`` only and the auth routes answer 503;
    ``main`` refuses to start in that state. ``idp_transport`` lets tests
    stand in for the identity provider."""
    settings = settings or HarnessSettings()
    app = FastAPI(title="mcp-siebel harness", version=__version__)
    app.state.settings = settings
    app.state.auth = None

    if settings.oidc.issuer and settings.oidc.client_id:
        client_secret = os.environ.get(settings.oidc.client_secret_env, "")
        if not client_secret:
            raise RuntimeError(
                f"environment variable {settings.oidc.client_secret_env} (the OIDC client secret) is not set"
            )
        cipher = TokenCipher.from_env(settings.storage.encryption_key_env)
        oidc = OidcClient(
            settings.oidc,
            redirect_uri=settings.public_base_url.rstrip("/") + "/auth/callback",
            client_secret=client_secret,
            transport=idp_transport,
        )
        app.state.auth = AuthService(settings, oidc, SessionStore(Store(settings.storage.sqlite_path)), cipher)

    @app.middleware("http")
    async def no_store(request: Request, call_next):  # type: ignore[no-untyped-def]
        # Sign-in and API responses are per user: never cacheable.
        response = await call_next(request)
        if request.url.path.startswith(("/auth", "/api")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        # Deliberately detail-free: the harness is a PoC reference app, and
        # health details (sessions, configuration) are nobody's business but
        # the operator's, who reads them from the logs.
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(api_router)

    # The built UI, last: it is a catch-all mount behind the routes above.
    static_dir = settings.ui.static_dir
    if static_dir and Path(static_dir).is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")

    return app
