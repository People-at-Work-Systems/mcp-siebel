"""get_signed_in_user — the who-am-I lookup (0.2.3 §8.2).

Enabled in the bundled spec (an operator can turn it off); empty input schema;
result is JSON text with the acting login, the identity kind
(human/trusted_header/demo) and whether Siebel has confirmed the session. No
Siebel call, no tokens, no subject, no issuer — ever.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from mcp_siebel.config import AppSettings
from mcp_siebel.identity import CallerIdentity
from mcp_siebel.tools import SessionContext, ToolRegistry

pytestmark = pytest.mark.asyncio


def _registry() -> ToolRegistry:
    return ToolRegistry(AppSettings(_env_file=None))


def _text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def test_bundled_entry_is_enabled_with_empty_schema() -> None:
    reg = _registry()
    tools = {t["name"]: t for t in reg.list_tools()}
    assert "get_signed_in_user" in tools
    tool = tools["get_signed_in_user"]
    assert tool["input_schema"]["properties"] == {}
    assert tool["input_schema"]["additionalProperties"] is False
    assert tool["annotations"]["readOnlyHint"] is True
    assert tool["annotations"]["openWorldHint"] is False


async def test_reports_the_dev_user_session() -> None:
    reg = _registry()
    session = SessionContext(
        session_id="s1",
        username="DEVX",
        identity=CallerIdentity(kind="trusted_header", login_hint="DEVX"),
    )
    result = await reg.call("get_signed_in_user", {}, session)
    payload = json.loads(_text_of(result))
    assert payload == {"login": "DEVX", "identity_kind": "trusted_header", "siebel_confirmed": False}


async def test_reports_a_human_identity_without_subject_or_issuer() -> None:
    reg = _registry()
    session = SessionContext(
        session_id="s1",
        identity=CallerIdentity(kind="human", login_hint="MSTERN", subject="sub-a", issuer="iss-a"),
    )
    session.siebel_confirmed = True
    result = await reg.call("get_signed_in_user", {}, session)
    text = _text_of(result)
    payload = json.loads(text)
    assert payload == {"login": "MSTERN", "identity_kind": "human", "siebel_confirmed": True}
    # No subject, no issuer, no token material in the answer.
    assert "sub-a" not in text
    assert "iss-a" not in text


async def test_reports_a_demo_session() -> None:
    reg = _registry()
    session = SessionContext(session_id="s1", username="demo", demo_authenticated=True)
    result = await reg.call("get_signed_in_user", {}, session)
    payload = json.loads(_text_of(result))
    assert payload == {"login": "demo", "identity_kind": "demo", "siebel_confirmed": False}


async def test_without_a_session_it_is_the_name_free_error() -> None:
    reg = _registry()
    result = await reg.call("get_signed_in_user", {}, None)
    assert result.get("isError") is True
    assert _text_of(result) == "No Siebel session for this connection."


async def test_makes_no_siebel_call() -> None:
    """The tool is answered entirely from the session — the Siebel client is
    never touched."""
    from unittest.mock import AsyncMock

    reg = _registry()
    client = AsyncMock()
    session = SessionContext(session_id="s1", username="DEVX", client=client, cache=AsyncMock())
    await reg.call("get_signed_in_user", {}, session)
    assert not client.called


def test_rest_call_answers_the_dev_user() -> None:
    """End to end over REST: the implicit dev session answers the call."""
    import mcp_siebel.http_server as http_server

    client = TestClient(http_server.app)
    response = client.post("/tools/get_signed_in_user", json={"arguments": {}})
    assert response.status_code == 200, response.text
    payload = json.loads(response.json()["content"][0]["text"])
    assert payload["login"] == http_server.settings.sso_dev_user
    assert payload["identity_kind"] in ("trusted_header", "demo")
    assert "session_id" not in response.json()
