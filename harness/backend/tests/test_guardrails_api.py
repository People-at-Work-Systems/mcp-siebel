"""The guardrails through the chat API: tool policy per role, topic filter
(rules and rules+llm with a scripted classifier), rate limit, audit entries
and the admin view. The model is scripted behind the real OpenAI-compatible
adapter; the MCP server is a fake."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_idp import FakeIdP
from fastapi.testclient import TestClient
from test_chat_api import (
    CSRF,
    READ,
    WRITE,
    FakeMcp,
    ScriptedLlm,
    calls,
    make_client,
    new_conversation,
    says,
    send,
)

from mcp_siebel_harness.config import GuardrailsConfig, HarnessSettings, LimitsConfig, TopicFilterConfig


def guarded(settings: HarnessSettings, **changes: Any) -> HarnessSettings:
    return settings.model_copy(update={"guardrails": GuardrailsConfig(**changes)})


def audit_rows(client: TestClient, **query: str) -> list[dict[str, Any]]:
    response = client.get("/api/admin/audit", params=query)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def as_roles(idp: FakeIdP, *roles: str, login: str = "CABLE", sub: str = "user-cable") -> None:
    idp.user.update({"roles": list(roles), "siebel_user": login, "sub": sub})


def sign_in_as(client: TestClient, idp: FakeIdP, *roles: str, **who: str) -> None:
    from conftest import sign_in

    as_roles(idp, *roles, **who)
    sign_in(client, idp)


# -- tool policy ---------------------------------------------------------------


def test_reader_is_not_offered_write_tools_and_a_forced_call_is_refused(
    settings: HarnessSettings, idp: FakeIdP
) -> None:
    mcp = FakeMcp()
    llm = ScriptedLlm(calls("w1", "create_account", name="X"), says("I cannot do that."))
    with make_client(settings, idp, mcp, llm) as client:
        # Writer role first would also work; here the person is only a reader (+ admin to read the log).
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        events = send(client, new_conversation(client), "Show my accounts")

        assert [t["function"]["name"] for t in llm.requests[0]["tools"]] == ["count"]  # the write tool is not offered
        assert mcp.calls == []  # and was never run, although the model asked
        result = dict(events)["tool_result"]
        assert result["refused"] is True and result["is_error"] is True
        assert "confirmation_required" not in [e for e, _ in events]

        rows = audit_rows(client, kind="tool")
        assert [(r["name"], r["outcome"], r["user"]) for r in rows] == [("create_account", "refused", "CABLE")]
        assert rows[0]["summary"] == '{"name":"X"}'


def test_writer_gets_the_write_tool_and_the_audit_records_the_outcome(settings: HarnessSettings, idp: FakeIdP) -> None:
    mcp = FakeMcp()
    llm = ScriptedLlm(calls("c1", "count", entity="account"), says("42"))
    with make_client(settings, idp, mcp, llm) as client:
        sign_in_as(client, idp, "siebel-writer", "harness-admin")
        send(client, new_conversation(client), "How many accounts do I have?")
        assert [t["function"]["name"] for t in llm.requests[0]["tools"]] == ["count", "create_account"]
        (row,) = audit_rows(client, kind="tool")
        assert (row["name"], row["outcome"], row["kind"]) == ("count", "ok", "tool")
        assert row["duration_ms"] is not None and row["conversation_id"]


def test_policy_is_applied_to_the_frozen_list_per_turn(settings: HarnessSettings, idp: FakeIdP) -> None:
    """The server's list is frozen per conversation; who may use what is decided each turn."""
    mcp = FakeMcp()
    llm = ScriptedLlm(says("one"), says("two"))
    config = guarded(settings, roles={"siebel-reader": {"allow": ["read_only"]}, "siebel-writer": {"allow": ["write"]}})
    with make_client(config, idp, mcp, llm) as client:
        sign_in_as(client, idp, "siebel-writer")
        conversation = new_conversation(client)
        send(client, conversation, "How many accounts?")
        assert [t["function"]["name"] for t in llm.requests[0]["tools"]] == ["create_account"]
        assert mcp.list_calls == 1


# -- no role / topic / rate limit ----------------------------------------------


def test_a_person_without_a_known_role_gets_a_clear_message_and_no_model_call(
    settings: HarnessSettings, idp: FakeIdP
) -> None:
    mcp, llm = FakeMcp(), ScriptedLlm()
    with make_client(settings, idp, mcp, llm) as client:
        sign_in_as(client, idp, "offline_access")
        conversation = new_conversation(client)
        events = send(client, conversation, "How many accounts?")
        assert events[-1][0] == "error" and events[-1][1]["code"] == "no_role"
        assert llm.requests == [] and mcp.tokens == []
        assert client.get(f"/api/conversations/{conversation}").json()["messages"] == []  # nothing stored


def test_off_topic_message_is_blocked_before_the_model_and_logged(settings: HarnessSettings, idp: FakeIdP) -> None:
    mcp, llm = FakeMcp(), ScriptedLlm()
    with make_client(settings, idp, mcp, llm) as client:
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        conversation = new_conversation(client)
        events = send(client, conversation, "What is the weather in Berlin?")
        assert [e for e, _ in events] == ["turn", "error"]
        assert events[-1][1]["code"] == "topic_blocked"
        assert llm.requests == []  # never reached the model
        assert client.get(f"/api/conversations/{conversation}").json()["messages"] == []
        (row,) = audit_rows(client, kind="guardrail")
        assert (row["name"], row["outcome"]) == ("topic_blocked", "blocked")
        assert "weather" in row["summary"]


def test_german_off_topic_message_is_blocked_too(settings: HarnessSettings, idp: FakeIdP) -> None:
    llm = ScriptedLlm()
    with make_client(settings, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader")
        events = send(client, new_conversation(client), "Wie wird das Wetter morgen?")
        assert events[-1][1]["code"] == "topic_blocked" and llm.requests == []


def test_topic_filter_can_be_turned_off(settings: HarnessSettings, idp: FakeIdP) -> None:
    llm = ScriptedLlm(says("It is sunny."))
    config = guarded(settings, topic_filter=TopicFilterConfig(mode="off"))
    with make_client(config, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader")
        events = send(client, new_conversation(client), "What is the weather in Berlin?")
        assert events[-1][0] == "done" and len(llm.requests) == 1


def test_rules_plus_llm_classifies_unsure_messages(settings: HarnessSettings, idp: FakeIdP) -> None:
    mcp = FakeMcp()
    # 1: classifier says BLOCKED. 2: classifier says ALLOWED, 3: the chat answer.
    llm = ScriptedLlm(says("BLOCKED"), says("ALLOWED"), says("Sure."))
    config = guarded(settings, topic_filter=TopicFilterConfig(mode="rules+llm"))
    with make_client(config, idp, mcp, llm) as client:
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        conversation = new_conversation(client)

        blocked = send(client, conversation, "tell me about your favourite colour")
        assert blocked[-1][1]["code"] == "topic_blocked"

        allowed = send(client, conversation, "and the second one?")
        assert allowed[-1][0] == "done"

        classifier_request, _, chat_request = llm.requests
        # The classifier saw the fixed instruction and the user's message only: no tools, no history.
        assert [m["role"] for m in classifier_request["messages"]] == ["system", "user"]
        assert classifier_request["messages"][1]["content"] == "tell me about your favourite colour"
        assert not classifier_request.get("tools")
        assert "ALLOWED or BLOCKED" in classifier_request["messages"][0]["content"]
        assert "mcp-siebel harness" in chat_request["messages"][0]["content"]
        assert [r["outcome"] for r in audit_rows(client, kind="guardrail")] == ["blocked"]


def test_rules_plus_llm_fails_closed_when_the_classifier_gives_no_answer(
    settings: HarnessSettings, idp: FakeIdP
) -> None:
    llm = ScriptedLlm(says("maybe?"))
    config = guarded(settings, topic_filter=TopicFilterConfig(mode="rules+llm"))
    with make_client(config, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader")
        events = send(client, new_conversation(client), "hmm, what about that other thing")
        assert events[-1][1]["code"] == "topic_unavailable" and len(llm.requests) == 1


def test_rate_limit_is_per_user_and_logged(settings: HarnessSettings, idp: FakeIdP) -> None:
    llm = ScriptedLlm(says("a"), says("b"), says("c"))
    config = guarded(settings, limits=LimitsConfig(requests_per_minute_per_user=2))
    with make_client(config, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        conversation = new_conversation(client)
        assert send(client, conversation, "How many accounts?")[-1][0] == "done"
        assert send(client, conversation, "How many contacts?")[-1][0] == "done"
        third = send(client, conversation, "How many orders?")
        assert third[-1][1]["code"] == "rate_limited" and len(llm.requests) == 2
        assert [r["name"] for r in audit_rows(client, kind="guardrail")] == ["rate_limited"]


# -- admin view ------------------------------------------------------------------


def test_audit_view_is_admin_only(settings: HarnessSettings, idp: FakeIdP) -> None:
    with make_client(settings, idp, FakeMcp(), ScriptedLlm()) as client:
        assert client.get("/api/admin/audit").status_code == 401  # signed out
        sign_in_as(client, idp, "siebel-writer")
        assert client.get("/api/admin/audit").status_code == 403
        assert client.get("/api/me").json()["admin"] is False
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        assert client.get("/api/admin/audit").status_code == 200
        assert client.get("/api/me").json()["admin"] is True
        # Read-only: there is no way to write or delete audit rows.
        assert client.delete("/api/admin/audit", headers=CSRF).status_code == 405
        assert client.post("/api/admin/audit", headers=CSRF).status_code == 405


def test_audit_view_filters_and_pages(settings: HarnessSettings, idp: FakeIdP) -> None:
    llm = ScriptedLlm(calls("c1", "count"), says("1"), calls("c2", "count"), says("2"))
    with make_client(settings, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        conversation = new_conversation(client)
        send(client, conversation, "How many accounts?")
        send(client, conversation, "How many contacts?")
        send(client, conversation, "What is the weather?")

        body = client.get("/api/admin/audit").json()
        assert body["total"] == 3 and [r["name"] for r in body["items"]] == ["topic_blocked", "count", "count"]
        assert len(audit_rows(client, user="cable")) == 3 and audit_rows(client, user="nobody") == []
        assert len(audit_rows(client, tool="count")) == 2
        assert [r["name"] for r in audit_rows(client, outcome="blocked")] == ["topic_blocked"]
        assert len(audit_rows(client, conversation=conversation)) == 3
        page = client.get("/api/admin/audit", params={"limit": 1, "offset": 1}).json()
        assert page["total"] == 3 and len(page["items"]) == 1
        assert client.get("/api/admin/audit", params={"kind": "bogus"}).status_code == 422
        assert client.get("/api/admin/audit", params={"limit": 1000}).status_code == 422


def test_audit_never_contains_a_token(settings: HarnessSettings, idp: FakeIdP) -> None:
    llm = ScriptedLlm(calls("c1", "count", password="hunter2", note="n"), says("done"))
    with make_client(settings, idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader", "harness-admin")
        send(client, new_conversation(client), "How many accounts?")
        dump = client.get("/api/admin/audit").text
        assert "hunter2" not in dump and "[redacted]" in dump
        for fragment in idp.token_fragments():
            assert fragment not in dump


# -- system prompt ---------------------------------------------------------------


def test_custom_system_prompt_comes_after_the_server_instructions(
    settings: HarnessSettings, idp: FakeIdP, tmp_path: Path
) -> None:
    prompt = tmp_path / "prompt.md"
    prompt.write_text("House rule: answer briefly.", encoding="utf-8")
    llm = ScriptedLlm(says("ok"))
    with make_client(guarded(settings, system_prompt_path=str(prompt)), idp, FakeMcp(), llm) as client:
        sign_in_as(client, idp, "siebel-reader")
        send(client, new_conversation(client), "How many accounts?")
        system = llm.requests[0]["messages"][0]["content"]
        assert system == "Server instructions: Siebel scope only.\n\nHouse rule: answer briefly."


@pytest.mark.parametrize("tools", [[READ], [READ, WRITE]])
def test_audit_table_exists_after_startup(settings: HarnessSettings, idp: FakeIdP, tools: list) -> None:
    with make_client(settings, idp, FakeMcp(tools), ScriptedLlm()) as client:
        sign_in_as(client, idp, "harness-admin")
        assert client.get("/api/admin/audit").json()["total"] == 0
