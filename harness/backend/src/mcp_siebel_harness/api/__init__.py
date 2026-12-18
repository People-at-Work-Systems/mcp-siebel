"""The harness's JSON API (``/api``). WP3: ``/api/me``; the conversation and
streaming endpoints follow in WP4, the admin audit view in WP6."""

from fastapi import APIRouter, Depends, Request

from ..auth import SessionContext, current_session

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/me")
async def me(request: Request, session: SessionContext = Depends(current_session)) -> dict[str, object]:
    """Who is signed in — never any token. The UI calls this first: a 401
    means "not signed in" and sends the browser to ``/auth/login``."""
    return {
        "sub": session.sub,
        "username": session.username,
        "siebel_login": session.siebel_login,
        "roles": session.roles,
        "default_language": request.app.state.settings.ui.default_language,
    }
