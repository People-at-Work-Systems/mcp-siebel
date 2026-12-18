"""The chat API end to end: sign-in through the fake IdP, a scripted model
behind the real OpenAI-compatible adapter, a fake MCP backend. Covers the
streamed turn, persistence, the frozen tool list, ownership isolation, CSRF,
the confirmation pause, cancellation, and the rule that no token ever shows up
in a response, a log line or the database."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import BASE, sign_in
from fake_idp import FakeIdP
from fastapi.testclient import TestClient

import mcp_siebel_harness.chat as chat_module
from mcp_siebel_harness.app import create_app
from mcp_siebel_harness.auth.service import SESSION_COOKIE
from mcp_siebel_harness.config import HarnessSettings, LlmConfig
from mcp_siebel_harness.mcp_client import McpUnavailableError, ToolInfo, ToolOutput
from mcp_siebel_harness.store import Store

CSRF = {"X-CSRF-Protection": "1"}
READ = ToolInfo("count", "Counts records", {"type": "object"}, read_only=True, destructive=False)
WRITE = ToolInfo("create_account", "Creates an account", {"type": "object"}, read_only=False, destructive=False)


# -- scripted model (OpenAI-compatible SSE) -----------------------------------


def _sse(*chunks: object) -> bytes:
    return "".join(f"data: {c if isinstance(c, str) else json.dumps(c)}\n\n" for c in chunks).encode()


def says(text: str) -> bytes:
    return _sse(
        {"choices": [{"delta": {"content": text}}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]}, "[DONE]"
    )


def calls(call_id: str, tool: str, /, **arguments: Any) -> bytes:
    fragment = {"index": 0, "id": call_id, "function": {"name": tool, "arguments": json.dumps(arguments)}}
    return _sse(
        {"choices": [{"delta": {"tool_calls": [fragment]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        "[DONE]",
    )


class ScriptedLlm:
    def __init__(self, *responses: bytes) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def transport(self) -> httpx2.MockTransport:
        def handler(request: httpx2.Request) -> httpx2.Response:
            self.requests.append(json.loads(request.content))
            return httpx2.Response(200, content=self.responses.pop(0))

        return httpx2.MockTransport(handler)


# -- fake MCP -----------------------------------------------------------------


class FakeMcp:
    def __init__(self, tools: list[ToolInfo] | None = None) -> None:
        self.tools = tools or [READ, WRITE]
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.tokens: list[str] = []
        self.list_calls = 0
        self.down = False

    def opener(self, token_provider):  # type: ignore[no-untyped-def]
        @asynccontextmanager
        async def session():  # type: ignore[no-untyped-def]
            if self.down:
                raise McpUnavailableError("The Siebel tool server is not reachable right now.")
            self.tokens.append(await token_provider())
            yield self

        return session()

    async def instructions(self) -> str:
        return "Server instructions: Siebel scope only."

    async def list_tools(self) -> list[ToolInfo]:
        self.list_calls += 1
        return self.tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutput:
        self.calls.append((name, arguments))
        return ToolOutput(f"result of {name}", False)


# -- fixtures -----------------------------------------------------------------


@pytest.fixture
def mcp() -> FakeMcp:
    return FakeMcp()


def make_client(settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp, llm: ScriptedLlm) -> TestClient:
    configured = settings.model_copy(update={"llm": LlmConfig(base_url="https://llm.test/v1", model="m")})
    # These tests exercise the loop with a write tool on offer: sign in as a writer.
    idp.user["roles"] = ["siebel-writer"]
    app = create_app(configured, idp_transport=idp.transport(), llm_transport=llm.transport(), open_mcp=mcp.opener)
    return TestClient(app, base_url=BASE, follow_redirects=False)


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) == 2 and lines[0].startswith("event: "):
            events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events


def new_conversation(client: TestClient) -> str:
    response = client.post("/api/conversations", json={}, headers=CSRF)
    assert response.status_code == 201
    return response.json()["id"]


def send(client: TestClient, conversation_id: str, text: str) -> list[tuple[str, dict[str, Any]]]:
    response = client.post(f"/api/conversations/{conversation_id}/messages", json={"content": text}, headers=CSRF)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


# -- tests --------------------------------------------------------------------


def test_turn_with_a_tool_call_streams_persists_and_uses_the_users_token(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp
) -> None:
    llm = ScriptedLlm(calls("c1", "count", entity="account"), says("You have 42 accounts."))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        events = send(client, conversation_id, "How many accounts do I have?")

        names = [e for e, _ in events]
        assert names == ["turn", "tool_call", "tool_result", "text", "done"]
        assert dict(events)["tool_call"]["arguments"] == {"entity": "account"}
        assert dict(events)["tool_result"]["content"] == "result of count"
        assert mcp.calls == [("count", {"entity": "account"})]

        # The MCP call was made with the signed-in user's access token.
        assert mcp.tokens == [idp.issued[0]]

        # The model saw: server instructions + harness prompt, the frozen tools, then the tool exchange.
        first, second = llm.requests
        system = first["messages"][0]["content"]
        assert system.startswith("Server instructions: Siebel scope only.") and "mcp-siebel harness" in system
        assert [t["function"]["name"] for t in first["tools"]] == ["count", "create_account"]
        assert [m["role"] for m in second["messages"]] == ["system", "user", "assistant", "tool"]

        # Persisted and retrievable; the title comes from the first message.
        detail = client.get(f"/api/conversations/{conversation_id}").json()
        assert detail["title"] == "How many accounts do I have?"
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "tool", "assistant"]
        assert detail["messages"][2]["meta"]["truncated"] is False
        assert detail["messages"][3]["content"] == "You have 42 accounts."
        assert [c["id"] for c in client.get("/api/conversations").json()] == [conversation_id]


def test_tool_list_is_frozen_for_the_conversation_and_history_is_replayed(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp
) -> None:
    llm = ScriptedLlm(says("First."), says("Second."))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        send(client, conversation_id, "one")
        mcp.tools = [READ]  # the server's tool list changes between turns …
        send(client, conversation_id, "two")

        assert mcp.list_calls == 1  # … but is only read once per conversation
        assert [t["function"]["name"] for t in llm.requests[1]["tools"]] == ["count", "create_account"]
        assert [m["content"] for m in llm.requests[1]["messages"][1:]] == ["one", "First.", "two"]
        assert len(mcp.tokens) == 2  # a new MCP session per turn


def test_confirmation_event_precedes_a_write_and_unanswered_confirmation_denies(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat_module, "CONFIRMATION_TIMEOUT", 0.05)
    llm = ScriptedLlm(calls("w1", "create_account", name="ACME"), says("I could not create it."))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        events = send(client, conversation_id, "create ACME")
        names = [e for e, _ in events]
        assert names.index("confirmation_required") < names.index("tool_result")
        assert dict(events)["confirmation_required"] == {
            "id": "w1",
            "name": "create_account",
            "arguments": {"name": "ACME"},
        }
        assert mcp.calls == []  # nobody confirmed: nothing was written
        assert dict(events)["tool_result"]["confirmation"] == "denied"


def test_confirmation_can_be_approved_or_denied_by_the_owner_only(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp
) -> None:
    for approve in (True, False):
        mcp.calls.clear()
        llm = ScriptedLlm(calls("w1", "create_account", name="ACME"), says("Finished."))
        with make_client(settings, idp, mcp, llm) as client:
            sign_in(client, idp)
            session = asyncio.run(client.app.state.auth.get_session(client.cookies[SESSION_COOKIE]))
            assert session is not None
            chat = client.app.state.chat
            conversation = chat.conversations.create(session.sub)

            async def run() -> list[tuple[str, dict[str, Any]]]:
                stream = await chat.stream_turn(session, conversation, "create ACME")
                out: list[bytes] = []
                async for frame in stream:
                    out.append(frame)
                    if frame.startswith(b"event: confirmation_required"):
                        # Somebody else cannot answer it; the owner can.
                        assert chat.resolve_confirmation("someone-else", conversation.id, "w1", True) is False
                        assert chat.resolve_confirmation(session.sub, conversation.id, "w1", approve) is True
                        assert chat.resolve_confirmation(session.sub, conversation.id, "w1", approve) is False
                return parse_sse(b"".join(out).decode())

            events = asyncio.run(run())
            assert (mcp.calls == [("create_account", {"name": "ACME"})]) is approve
            assert dict(events)["tool_result"]["confirmation"] == ("approved" if approve else "denied")


def test_closing_the_stream_cancels_the_turn_and_keeps_complete_exchanges(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp
) -> None:
    llm = ScriptedLlm(calls("w1", "create_account", name="ACME"))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in(client, idp)
        session = asyncio.run(client.app.state.auth.get_session(client.cookies[SESSION_COOKIE]))
        assert session is not None
        chat = client.app.state.chat
        conversation = chat.conversations.create(session.sub)

        async def run() -> None:
            stream = await chat.stream_turn(session, conversation, "create ACME")
            async for frame in stream:
                if frame.startswith(b"event: confirmation_required"):
                    break  # the browser goes away while the turn waits for the user
            await stream.aclose()

        asyncio.run(run())
        stored = chat.conversations.messages(session.sub, conversation.id)
        assert [m.message.role for m in stored] == ["user", "assistant"]  # no dangling tool call
        assert stored[1].message.content.startswith("⚠") and not stored[1].message.tool_calls
        assert mcp.calls == []
        assert (session.sub, conversation.id) not in chat._active  # the conversation is free again


def test_mcp_down_reports_an_error_and_stores_the_question(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp
) -> None:
    mcp.down = True
    with make_client(settings, idp, mcp, ScriptedLlm()) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        events = send(client, conversation_id, "hello")
        assert events[-1] == (
            "error",
            {"code": "mcp_unavailable", "message": "The Siebel tool server is not reachable right now."},
        )
        stored = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
        assert [m["role"] for m in stored] == ["user", "assistant"]


def test_a_user_never_reaches_another_users_conversation(settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp) -> None:
    llm = ScriptedLlm(says("Alice's answer."))
    with make_client(settings, idp, mcp, llm) as alice:
        sign_in(alice, idp)
        conversation_id = new_conversation(alice)
        send(alice, conversation_id, "private question")

        idp.user = {"sub": "user-ccheng", "preferred_username": "ccheng", "siebel_user": "CCHENG", "roles": []}
        with TestClient(alice.app, base_url=BASE, follow_redirects=False) as bob:
            sign_in(bob, idp)
            assert bob.get("/api/conversations").json() == []
            path = f"/api/conversations/{conversation_id}"
            assert bob.get(path).status_code == 404
            assert bob.patch(path, json={"title": "x"}, headers=CSRF).status_code == 404
            assert bob.delete(path, headers=CSRF).status_code == 404
            assert bob.post(f"{path}/messages", json={"content": "hi"}, headers=CSRF).status_code == 404
            assert bob.post(f"{path}/confirmations/c1", json={"approve": True}, headers=CSRF).status_code == 404
        assert alice.get(f"/api/conversations/{conversation_id}").status_code == 200


def test_requires_session_and_csrf_header(settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp) -> None:
    with make_client(settings, idp, mcp, ScriptedLlm()) as client:
        assert client.get("/api/conversations").status_code == 401
        assert client.post("/api/conversations", json={}, headers=CSRF).status_code == 401
        sign_in(client, idp)
        assert client.post("/api/conversations", json={}).status_code == 403  # no CSRF header
        conversation_id = new_conversation(client)
        path = f"/api/conversations/{conversation_id}"
        assert client.post(f"{path}/messages", json={"content": "x"}).status_code == 403
        assert client.delete(path).status_code == 403


def test_conversation_management_and_message_limit(settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp) -> None:
    with make_client(settings, idp, mcp, ScriptedLlm()) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        path = f"/api/conversations/{conversation_id}"
        assert client.patch(path, json={"title": "Renamed"}, headers=CSRF).json()["title"] == "Renamed"
        too_long = "x" * (settings.guardrails.limits.max_message_chars + 1)
        assert client.post(f"{path}/messages", json={"content": too_long}, headers=CSRF).status_code == 413
        assert client.post(f"{path}/messages", json={"content": ""}, headers=CSRF).status_code == 422
        assert client.delete(path, headers=CSRF).status_code == 204
        assert client.get(path).status_code == 404


def test_no_token_ever_leaves_the_server(
    settings: HarnessSettings, idp: FakeIdP, mcp: FakeMcp, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    caplog.set_level(logging.DEBUG)
    llm = ScriptedLlm(calls("c1", "count"), says("Done."))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in(client, idp)
        conversation_id = new_conversation(client)
        bodies = [
            client.get("/api/me").text,
            client.post(f"/api/conversations/{conversation_id}/messages", json={"content": "go"}, headers=CSRF).text,
            client.get(f"/api/conversations/{conversation_id}").text,
            client.get("/api/conversations").text,
        ]
        # What the model provider received.
        bodies.append(json.dumps(llm.requests))

    store = Store(settings.storage.sqlite_path)
    with store.connection() as conn:
        message_dump = json.dumps([list(r) for r in conn.execute("SELECT * FROM messages").fetchall()], default=str)
        conv_dump = json.dumps([list(r) for r in conn.execute("SELECT * FROM conversations").fetchall()], default=str)
    haystacks = [*bodies, caplog.text, message_dump, conv_dump]

    assert mcp.tokens, "the MCP backend must have received the user's token (the test would be vacuous otherwise)"
    for fragment in idp.token_fragments():
        for haystack in haystacks:
            assert fragment not in haystack
