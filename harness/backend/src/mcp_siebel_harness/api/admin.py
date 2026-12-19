"""The admin audit view: ``GET /api/admin/audit``. Only people with the
configured admin role (``guardrails.admin_role``) may read it; everybody else
gets 403. Read-only — the audit log has no write or delete endpoint."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..audit import AuditEntry
from ..auth import SessionContext, current_session

router = APIRouter(prefix="/admin")


def require_admin(request: Request, session: SessionContext = Depends(current_session)) -> SessionContext:
    if request.app.state.settings.guardrails.admin_role not in session.roles:
        raise HTTPException(status_code=403, detail="admin_role_required")
    return session


def _entry(item: AuditEntry) -> dict[str, Any]:
    return {
        "id": item.id,
        "time": datetime.fromtimestamp(item.ts).astimezone().isoformat(timespec="seconds"),
        "kind": item.kind,
        "user": item.siebel_login or item.sub,
        "sub": item.sub,
        "conversation_id": item.conversation_id,
        "name": item.name,
        "outcome": item.outcome,
        "summary": item.summary,
        "duration_ms": item.duration_ms,
    }


@router.get("/audit")
async def audit(
    request: Request,
    _admin: SessionContext = Depends(require_admin),
    kind: str = Query(default="", pattern="^(tool|guardrail)?$"),
    user: str = Query(default="", max_length=200),
    tool: str = Query(default="", max_length=200),
    outcome: str = Query(default="", max_length=60),
    conversation: str = Query(default="", max_length=64),
    since: int | None = Query(default=None, ge=0, description="Unix seconds"),
    until: int | None = Query(default=None, ge=0, description="Unix seconds"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    log = request.app.state.audit
    if log is None:
        raise HTTPException(status_code=503, detail="audit_not_configured")
    items, total = log.query(
        kind=kind,
        user=user,
        tool=tool,
        outcome=outcome,
        conversation_id=conversation,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return {"items": [_entry(i) for i in items], "total": total, "limit": limit, "offset": offset}
