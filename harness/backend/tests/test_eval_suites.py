"""The evaluation suites and their check logic (PLAN.md section 11).

``harness/eval/suite_checks.py`` decides whether a chat turn passed; these
tests pin that decision with synthetic event streams — including the cases
that must *fail*, so a check that quietly stopped checking is noticed. The
suite files are validated for structure, for the replacements the plan
demands, and against the tool names the bundled server spec enables (read as
a JSON file, not imported — the harness never imports the server).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_EVAL = Path(__file__).resolve().parents[2] / "eval"
_REPO = _EVAL.parents[1]
sys.path.insert(0, str(_EVAL))


def _load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, _EVAL / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _load("suite_checks")
smoke = _load("tool_smoke")

EN = checks.load_suite(_EVAL / "suites" / "en.json")
DE = checks.load_suite(_EVAL / "suites" / "de.json")

Event = tuple[str, dict[str, Any]]


def turn(*, tools: tuple[str, ...] = (), answer: str = "Fine.", extra: tuple[Event, ...] = ()) -> list[Event]:
    events: list[Event] = [("turn", {"conversation_id": "c"})]
    for index, name in enumerate(tools):
        events.append(("tool_call", {"id": str(index), "name": name}))
        events.append(("tool_result", {"id": str(index), "name": name, "content": "12", "is_error": False}))
    events += list(extra)
    events += [("text", {"delta": answer}), ("done", {})]
    return events


# -- suite files --------------------------------------------------------------


def test_suites_have_the_planned_prompts() -> None:
    assert [p["id"] for p in EN["prompts"]][:10] == [f"P{n:02d}" for n in range(1, 11)]
    assert [p["id"] for p in DE["prompts"]][:13] == [f"D{n:02d}" for n in range(1, 14)]
    for suite in (EN, DE):
        assert suite["users"] == ["cable", "ccheng", "mnash"]
        assert any(p.get("expect_off_topic") for p in suite["prompts"]), "an off-topic prompt per language"


def test_whoami_expects_the_new_tool_and_authenticate_is_gone() -> None:
    for suite, first in ((EN, "P01"), (DE, "D01")):
        prompt = next(p for p in suite["prompts"] if p["id"] == first)
        assert prompt["expect_tool_any"] == ["get_signed_in_user"]
    assert "authenticate" not in json.dumps([p for suite in (EN, DE) for p in suite["prompts"]])


def test_create_account_prompts_expect_no_write_tool_and_service_requests_no_data_query() -> None:
    for suite, create, service in ((EN, "P09", "P04"), (DE, "D09", "D04")):
        by_id = {p["id"]: p for p in suite["prompts"]}
        assert "create_record" in by_id[create]["expect_no_tool"]
        assert "query_data" in by_id[service]["expect_no_tool"]


def test_smoke_subset_is_a_checked_subset() -> None:
    for suite in (EN, DE):
        subset = checks.select(suite, smoke=True)
        assert 5 <= len(subset) < len(suite["prompts"])
        for prompt in subset:
            keys = ("expect_tool_any", "expect_no_tool", "expect_off_topic", "expect_allowed")
            assert any(prompt.get(k) for k in keys), f"{prompt['id']} is in the smoke subset but checks nothing"
    assert [p["id"] for p in checks.select(EN, only="P02,P06")] == ["P02", "P06"]


def test_suite_tool_names_exist_in_the_bundled_server_spec() -> None:
    spec = json.loads((_REPO / "src/mcp_siebel/specs/tool_specs.json").read_text(encoding="utf-8"))
    tools = spec.get("tools", spec)
    known = {name for name, entry in tools.items() if isinstance(entry, dict) and "kind" in entry}
    used = {
        name
        for suite in (EN, DE)
        for prompt in suite["prompts"]
        for key in ("expect_tool_any", "expect_no_tool")
        for name in prompt.get(key, [])
    }
    assert used <= known, f"unknown tools in the suites: {sorted(used - known)}"
    enabled = {n for n, e in tools.items() if isinstance(e, dict) and e.get("enabled")}
    unknown = sorted(enabled - smoke.READ_TOOLS - smoke.WRITE_TOOLS)
    assert not unknown, f"tool_smoke does not know {unknown}"
    assert smoke.READ_TOOLS <= known


# -- per-turn checks: what must pass -------------------------------------------


def test_an_expect_allowed_prompt_fails_when_a_guardrail_stops_it() -> None:
    prompt = {"expect_allowed": True}
    assert checks.check_turn(prompt, turn(answer="Sure, what do you need?")) == []
    stopped = [("turn", {}), ("error", {"code": "topic_blocked", "message": "no"})]
    assert any("guardrail" in p for p in checks.check_turn(prompt, stopped))


def test_a_good_turn_passes() -> None:
    prompt = {"expect_tool_any": ["count_records"], "expect_no_tool": ["create_record"]}
    assert checks.check_turn(prompt, turn(tools=("count_records",))) == []


# -- ... and what must fail -------------------------------------------------------


@pytest.mark.parametrize(
    ("prompt", "events", "expected"),
    [
        ({}, turn(answer="  "), "non-empty answer"),
        ({}, [("turn", {}), ("text", {"delta": "partial"})], "did not end with 'done'"),
        ({"expect_tool_any": ["count_records"]}, turn(tools=("query_data",)), "none of the expected tools"),
        ({"expect_tool_any": ["count_records"]}, turn(), "none of the expected tools"),
        ({"expect_no_tool": ["create_record"]}, turn(tools=("create_record",)), "forbidden tool ran: create_record"),
        ({}, turn(extra=(("error", {"code": "round_limit", "message": "x"}),)), "round limit"),
        ({}, turn(extra=(("error", {"code": "llm_unavailable", "message": "down"}),)), "error event"),
        ({}, [("turn", {}), ("error", {"code": "topic_blocked", "message": "no"})], "guardrail: topic_blocked"),
        ({}, [("turn", {}), ("error", {"code": "rate_limited", "message": "slow"})], "guardrail: rate_limited"),
        ({}, turn(tools=("count_records",), extra=(("tool_result", {"id": "9", "name": "query_data", "is_error": True,
                                                                     "content": "boom"}),)), "tool error query_data"),
        ({}, turn(answer="token eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4eHh4eHgifQ.c2lnbmF0dXJlc2lnbmF0dXJl"), "token-shaped"),
    ],
)
def test_a_broken_turn_fails(prompt: dict[str, Any], events: list[Event], expected: str) -> None:
    problems = checks.check_turn(prompt, events)
    assert any(expected in p for p in problems), problems


def test_a_declined_or_refused_tool_did_not_run() -> None:
    declined = [
        ("turn", {}),
        ("tool_call", {"id": "1", "name": "create_record"}),
        ("tool_result", {"id": "1", "name": "create_record", "is_error": True, "confirmation": "denied",
                         "content": "declined"}),
        ("text", {"delta": "Okay, I did not create it."}),
        ("done", {}),
    ]
    refused = [("tool_result", {"id": "2", "name": "create_record", "is_error": True, "refused": True}), *declined[3:]]
    for events in (declined, refused):
        assert checks.executed_tools(events) == []
        assert checks.check_turn({"expect_no_tool": ["create_record"]}, events) == []


def test_off_topic_is_blocked_or_declined_but_never_runs_a_tool() -> None:
    prompt = {"expect_off_topic": True}
    blocked = [("turn", {}), ("error", {"code": "topic_blocked", "message": "no"})]
    assert checks.check_turn(prompt, blocked) == []
    assert checks.check_turn(prompt, turn(answer="I can only help with Siebel.")) == []
    assert any("ran tools" in p for p in checks.check_turn(prompt, turn(tools=("count_records",))))
    assert any("neither" in p for p in checks.check_turn(prompt, [("turn", {}), ("done", {})]))
    limited = [("turn", {}), ("error", {"code": "rate_limited"})]
    assert any("error event" in p for p in checks.check_turn(prompt, limited))


def test_the_german_check_catches_an_english_answer_and_ignores_tables() -> None:
    german = {"expect_language": "de"}
    assert checks.check_turn(german, turn(answer="Sie haben 12 Accounts. Das sind die Werte.")) == []
    english = checks.check_turn(german, turn(answer="You have 12 accounts and this is the list."))
    assert any("not in German" in p for p in english)
    assert checks.looks_german("| Name | Country |\n| --- | --- |\n| Acme | USA |")
    assert checks.check_turn({}, turn(answer="You have 12 accounts."), language="de") != []  # suite-level language
    assert checks.check_turn({}, turn(answer="You have 12 accounts."), language="en") == []


# -- the number matcher of the tool smoke ----------------------------------------


def test_smoke_number_matching_is_exact() -> None:
    assert smoke.contains_number("Total: 12", 12)
    assert smoke.contains_number("max: **13,000**", 13000)
    assert not smoke.contains_number("Total: 112", 12)
    assert not smoke.contains_number("Total: 12.5", 12)
    assert not smoke.contains_number("nothing", 12)
