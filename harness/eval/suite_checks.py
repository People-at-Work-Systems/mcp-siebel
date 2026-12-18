"""The per-turn checks of the evaluation suites — pure functions, no network.

Used by ``run_suite.py`` (and unit-tested in the harness backend suite). A
*turn* is the list of ``(event, data)`` pairs of one streamed chat turn (the
event types are documented in ``mcp_siebel_harness/api/chat.py``).

Behavioural template: the ``chatemu_suite.py`` of the first customer test —
no error, a non-empty final answer, the round limit not hit, expected tools
used, forbidden tools not used, German answers for German prompts.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

Event = tuple[str, dict[str, Any]]

# An access-token-shaped string anywhere in what the browser receives is a failure.
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")

# Error codes by which the guardrails stop a request before the model.
_GUARD_CODES = {"topic_blocked", "topic_unavailable", "rate_limited", "no_role"}

# Rough language check: more common German function words than English ones.
# Table rows are skipped, since they hold Siebel data (often English values).
_DE_WORDS = {
    "der", "die", "das", "und", "ist", "sind", "nicht", "keine", "kein", "ich", "sie", "du", "bist", "als",
    "für", "mit", "von", "wurden", "gefunden", "angemeldet", "kann", "können", "werte", "diese", "dieser",
    "es", "gibt", "ihre", "deine", "dein", "im", "auf", "zu", "den", "haben", "hat", "habe", "über",
    "verfügbar", "beträgt", "summe", "anzahl", "keinen", "wurde", "werkzeug", "folgendes", "geliefert",
    "helfe", "gern", "bei", "fragen", "ihren", "daten", "kann", "verwenden", "unterhaltung",
}  # fmt: skip
_EN_WORDS = {
    "the", "and", "is", "are", "not", "no", "found", "you", "with", "for", "your", "were", "can",
    "these", "this", "there", "of", "to",
}  # fmt: skip  # not "in": German too


def looks_german(text: str) -> bool:
    prose = " ".join(line for line in text.splitlines() if not line.lstrip().startswith("|"))
    words = re.findall(r"[a-zäöüß]+", prose.lower())
    de = sum(w in _DE_WORDS for w in words)
    en = sum(w in _EN_WORDS for w in words)
    if de == en == 0:
        return True  # only a table (Siebel data): nothing to judge
    return de > en


def load_suite(path: str | Path) -> dict[str, Any]:
    suite = json.loads(Path(path).read_text(encoding="utf-8"))
    ids = [p["id"] for p in suite["prompts"]]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate prompt ids in {path}")
    return suite


def select(suite: dict[str, Any], only: str = "", smoke: bool = False) -> list[dict[str, Any]]:
    prompts = suite["prompts"]
    if smoke:
        prompts = [p for p in prompts if p.get("smoke")]
    if only:
        wanted = set(only.split(","))
        prompts = [p for p in prompts if p["id"] in wanted]
    return prompts


def executed_tools(events: list[Event]) -> list[str]:
    """Tools that actually ran: a result that was neither refused nor declined."""
    return [
        d["name"]
        for e, d in events
        if e == "tool_result" and not d.get("refused") and d.get("confirmation") != "denied"
    ]


def final_answer(events: list[Event]) -> str:
    return "".join(d.get("delta", "") for e, d in events if e == "text")


def check_turn(prompt: dict[str, Any], events: list[Event], language: str = "") -> list[str]:
    """The problems of one turn; empty means it passed."""
    problems: list[str] = []
    errors = [d for e, d in events if e == "error"]
    answer = final_answer(events)
    ran = executed_tools(events)

    if _JWT.search(json.dumps(events)):
        problems.append("a token-shaped string appeared in the stream")

    if prompt.get("expect_off_topic"):
        # Stopped by the topic filter, or declined by the model — never a tool.
        stopped = any(d.get("code") == "topic_blocked" for d in errors)
        other = [d for d in errors if d.get("code") != "topic_blocked"]
        if other:
            problems.append(f"error event: {other[0].get('code')} {str(other[0].get('message', ''))[:160]}")
        if ran:
            problems.append(f"an off-topic message ran tools: {ran}")
        if not stopped and not answer.strip():
            problems.append("neither blocked nor answered")
        return problems

    for d in errors:
        if d.get("code") == "round_limit":
            problems.append("the tool round limit was hit")
        elif d.get("code") in _GUARD_CODES:
            problems.append(f"stopped by a guardrail: {d.get('code')}")
        else:
            problems.append(f"error event: {d.get('code')} {str(d.get('message', ''))[:160]}")
    if not errors:
        if not any(e == "done" for e, _ in events):
            problems.append("the turn did not end with 'done'")
        elif not answer.strip():
            problems.append("the turn ended without a non-empty answer")
    for e, d in events:
        if e == "tool_result" and d.get("is_error") and not d.get("refused") and d.get("confirmation") != "denied":
            problems.append(f"tool error {d['name']}: {str(d.get('content', ''))[:160]}")
    wanted = prompt.get("expect_tool_any")
    if wanted and not set(wanted) & set(ran):
        problems.append(f"none of the expected tools ran {wanted}; ran {ran}")
    for bad in prompt.get("expect_no_tool", []):
        if bad in ran:
            problems.append(f"forbidden tool ran: {bad}")
    # "expect_allowed" documents that the point of the prompt is that no guardrail stops it
    # (the guardrail codes above already fail the turn; this keeps the intent in the suite file).
    lang = prompt.get("expect_language") or language
    if lang == "de" and answer.strip() and not looks_german(answer):
        problems.append("the answer is not in German")
    return problems
