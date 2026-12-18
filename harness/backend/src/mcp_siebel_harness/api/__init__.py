"""The harness's JSON API (``/api``): ``/api/me``, the chat endpoints and the
admin audit view (admin role only). Every unsafe request needs the CSRF header
(``require_csrf`` on the router); every endpoint needs a signed-in session."""

from fastapi import APIRouter, Depends, Request

from ..auth import SessionContext, current_session
from ..auth.csrf import require_csrf
from .admin import router as admin_router
from .chat import router as chat_router

router = APIRouter(prefix="/api", tags=["api"], dependencies=[Depends(require_csrf)])


@router.get("/me")
async def me(request: Request, session: SessionContext = Depends(current_session)) -> dict[str, object]:
    """Who is signed in — never any token. The UI calls this first: a 401
    means "not signed in" and sends the browser to ``/auth/login``."""
    return {
        "sub": session.sub,
        "username": session.username,
        "siebel_login": session.siebel_login,
        "roles": session.roles,
        # Whether the audit view is open to this person (the UI shows a link).
        "admin": request.app.state.settings.guardrails.admin_role in session.roles,
        "default_language": request.app.state.settings.ui.default_language,
    }


router.include_router(chat_router)
router.include_router(admin_router)
