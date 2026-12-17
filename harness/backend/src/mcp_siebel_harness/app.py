"""The FastAPI application factory.

WP1 skeleton: the app with its ``/health`` endpoint. Later work packages add
the auth routers (WP3), the chat/streaming API (WP4), the static UI mount
(WP5) and the admin audit view (WP6). All security logic lives in this
backend — the Next.js UI is a static export served by it.
"""

from __future__ import annotations

from fastapi import FastAPI

from . import __version__


def create_app(settings: object | None = None) -> FastAPI:
    """Build the harness app. ``settings`` (a ``config.HarnessSettings``) is
    optional in the skeleton; later work packages make it required."""
    app = FastAPI(title="mcp-siebel harness", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:
        # Deliberately detail-free: the harness is a PoC reference app, and
        # health details (sessions, configuration) are nobody's business but
        # the operator's, who reads them from the logs.
        return {"status": "ok"}

    return app
