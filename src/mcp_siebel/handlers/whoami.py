"""Who the connection acts as — ``get_signed_in_user`` (0.2.3).

A read-only self-lookup with no arguments: the identity comes from the session
the transport created, never from the caller. The answer is JSON text with the
acting Siebel login, the identity kind (human / trusted_header / demo) and
whether a Siebel call of this session has already succeeded. It makes no
Siebel call and never reveals tokens, subjects or issuers.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..common import _error, _text

if TYPE_CHECKING:
    from ..tools import ToolContext


async def _get_signed_in_user(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    session = ctx.session
    if session is None:
        return _error("No Siebel session for this connection.")
    identity = session.identity
    login = session.username or (identity.login_hint if identity is not None else None)
    kind = "demo" if session.demo_authenticated else (identity.kind if identity is not None else "trusted_header")
    return _text(
        json.dumps(
            {"login": login, "identity_kind": kind, "siebel_confirmed": session.siebel_confirmed},
        )
    )
