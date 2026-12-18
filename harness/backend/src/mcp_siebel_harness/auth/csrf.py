"""CSRF protection for state-changing requests (PLAN.md section 8.3).

The session cookie is ``SameSite=Lax``, which already keeps it off cross-site
POSTs. On top, every unsafe request must carry a custom header — one a
cross-site form or simple request cannot set, and one a cross-origin
``fetch`` could only add after a CORS preflight, which the harness never
grants — and, when the browser sends an ``Origin``, it must be the harness's
own. Non-browser clients (the evaluation scripts) simply send the header.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import HTTPException, Request

CSRF_HEADER = "X-CSRF-Protection"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def public_origin(public_base_url: str) -> str:
    parts = urlsplit(public_base_url)
    return f"{parts.scheme}://{parts.netloc}"


def require_csrf(request: Request) -> None:
    """FastAPI dependency; a no-op for safe methods."""
    if request.method in _SAFE_METHODS:
        return
    if request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status_code=403, detail="csrf_header_missing")
    origin = request.headers.get("origin")
    if origin is not None and origin != public_origin(request.app.state.settings.public_base_url):
        raise HTTPException(status_code=403, detail="csrf_origin_mismatch")
