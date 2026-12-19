"""HTTP surface of the sign-in: ``/auth/login``, ``/auth/callback``,
``/auth/logout``, and the ``current_session`` dependency the API uses."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .csrf import require_csrf
from .oidc import IdpUnavailableError
from .service import LOGIN_COOKIE, LOGIN_STATE_TTL, SESSION_COOKIE, AuthService, LoginFailedError, SessionContext

log = logging.getLogger("mcp_siebel_harness.auth")

router = APIRouter(prefix="/auth", tags=["auth"])

# Fixed messages keyed by a short code: nothing the IdP or the browser sent is
# ever reflected into the page.
_ERRORS = {
    "idp_unavailable": (
        503,
        "The identity provider is not reachable right now. Please try again in a moment. / "
        "Der Identitätsanbieter ist gerade nicht erreichbar. Bitte versuchen Sie es gleich noch einmal.",
    ),
    "idp_refused": (
        400,
        "The identity provider refused the sign-in. / Der Identitätsanbieter hat die Anmeldung abgelehnt.",
    ),
    "failed": (
        400,
        "The sign-in could not be completed. Please start again. / "
        "Die Anmeldung konnte nicht abgeschlossen werden. Bitte starten Sie neu.",
    ),
}


def _auth(request: Request) -> AuthService:
    auth: AuthService | None = request.app.state.auth
    if auth is None:
        raise HTTPException(status_code=503, detail="auth_not_configured")
    return auth


def _error_page(code: str) -> HTMLResponse:
    status, message = _ERRORS[code]
    html = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Sign-in</title>'
        f'<body style="font-family:system-ui;max-width:36rem;margin:4rem auto"><p>{message}</p>'
        '<p><a href="/auth/login">Sign in / Anmelden</a></p></body></html>'
    )
    response = HTMLResponse(html, status_code=status)
    response.delete_cookie(LOGIN_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/login")
async def login(request: Request, next: str = "/") -> Response:
    auth = _auth(request)
    try:
        url, state = await auth.begin_login(next)
    except IdpUnavailableError:
        return _error_page("idp_unavailable")
    response = RedirectResponse(url, status_code=302)
    # Binds this login to this browser; the callback must present it.
    response.set_cookie(
        LOGIN_COOKIE, state, max_age=LOGIN_STATE_TTL, path="/", secure=True, httponly=True, samesite="lax"
    )
    return response


@router.get("/callback")
async def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    iss: str | None = None,
) -> Response:
    auth = _auth(request)
    if error is not None:
        # An error from the IdP (access_denied …). Logged by code only.
        log.info("IdP returned an error to the callback: %s", error[:60])
        return _error_page("idp_refused")
    if not code or not state:
        return _error_page("failed")
    try:
        session_id, return_to = await auth.complete_login(code, state, request.cookies.get(LOGIN_COOKIE), iss)
    except LoginFailedError as exc:
        log.info("sign-in failed: %s", exc.code)
        return _error_page("idp_refused" if exc.code == "code_rejected" else "failed")
    except IdpUnavailableError:
        return _error_page("idp_unavailable")
    response = RedirectResponse(return_to, status_code=302)
    response.delete_cookie(LOGIN_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=auth.absolute_seconds,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return response


@router.post("/logout", dependencies=[Depends(require_csrf)])
async def logout(request: Request) -> Response:
    """Ends the session; the UI then navigates to ``redirect_to`` (the IdP's
    logout page, which returns to the harness). POST + CSRF header, so a
    foreign page cannot sign anybody out."""
    auth = _auth(request)
    redirect_to = await auth.logout(request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"redirect_to": redirect_to})
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


async def current_session(request: Request) -> SessionContext:
    """Dependency: the signed-in user, or 401 (no/expired session) / 503 (the
    IdP is needed for a refresh and is unreachable)."""
    auth = _auth(request)
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        raise HTTPException(status_code=401, detail="not_authenticated")
    try:
        session = await auth.get_session(cookie)
    except IdpUnavailableError as exc:
        raise HTTPException(status_code=503, detail="idp_unavailable") from exc
    if session is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return session
