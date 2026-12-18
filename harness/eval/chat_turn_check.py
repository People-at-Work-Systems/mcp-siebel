"""A chat turn against the running local stack, scripted like the browser UI.

Signs in through the real BFF flow (``bff_login_check.py`` helpers), then, as
the chosen user:

1. creates a conversation and sends "How many accounts do I have?" — expects
   the streamed events ``turn`` → ``tool_call`` (a read tool) → ``tool_result``
   (no error) → ``text`` → ``done``, a final answer, and no token anywhere in
   the stream;
2. sends a slow question ("Answer slowly") and checks the text arrives
   *incrementally through Traefik* — the first text event well before the last
   (a buffering proxy would deliver everything at the end);
3. reads the conversation back (messages and title persisted) and lists it;
4. sends a follow-up in the same conversation (history is replayed);
5. checks another user's conversation id is 404 for this user (``--other-user``
   signs a second user in and tries to read the first user's conversation);
6. signs out.

Works with the scripted llm-mock (the stack default) and with a real model
(``--real-llm``: the prompts stay, the exact-answer checks are skipped).

    KC_SAMPLE_PASSWORD=... uv run python harness/eval/chat_turn_check.py --user cable --other-user ccheng
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx
from bff_login_check import _COOKIE, _JWT, _keycloak_login, check, _failures  # noqa: PLC2701

_DEFAULT_CA = Path(__file__).resolve().parents[1] / "deploy" / "certs" / "rootCA.pem"


def sign_in(base: str, ca: str, user: str, password: str) -> httpx.Client:
    client = httpx.Client(
        verify=ssl.create_default_context(cafile=ca), timeout=60, follow_redirects=False, base_url=base
    )
    location = client.get("/auth/login").headers["location"]
    sign = _keycloak_login(client, client.get(location), user, password)
    done = client.get(sign.headers["location"])
    if done.status_code != 302 or not client.cookies.get(_COOKIE):
        raise SystemExit(f"FAIL: sign-in as {user} did not produce a session")
    return client


def stream_turn(client: httpx.Client, conversation_id: str, text: str, base: str) -> list[tuple[str, dict[str, Any], float]]:
    """POST a message; return (event, data, seconds since the request) per SSE event."""
    events: list[tuple[str, dict[str, Any], float]] = []
    started = time.monotonic()
    headers = {"X-CSRF-Protection": "1", "Origin": base}
    with client.stream(
        "POST", f"/api/conversations/{conversation_id}/messages", json={"content": text}, headers=headers
    ) as response:
        if response.status_code != 200:
            response.read()
            raise SystemExit(f"FAIL: POST messages -> {response.status_code} {response.text[:200]}")
        check(response.headers["content-type"].startswith("text/event-stream"), "the turn is an event stream")
        event = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                events.append((event, json.loads(line[6:]), time.monotonic() - started))
    return events


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="cable")
    parser.add_argument("--other-user", default="", help="a second user who must not see the first user's conversation")
    parser.add_argument("--password", default=os.environ.get("KC_SAMPLE_PASSWORD", ""))
    parser.add_argument("--base", default="https://chat.localhost")
    parser.add_argument("--ca", default=str(_DEFAULT_CA))
    parser.add_argument("--real-llm", action="store_true", help="skip the checks that need the scripted llm-mock")
    args = parser.parse_args()
    if not args.password:
        parser.error("no password: pass --password or set KC_SAMPLE_PASSWORD")
    csrf = {"X-CSRF-Protection": "1", "Origin": args.base}

    client = sign_in(args.base, args.ca, args.user, args.password)
    me = client.get("/api/me").json()
    check(me.get("username") == args.user, f"signed in as {args.user}")

    conversation = client.post("/api/conversations", json={}, headers=csrf)
    check(conversation.status_code == 201, "conversation created")
    cid = conversation.json()["id"]

    # 1 -- a tool call
    events = stream_turn(client, cid, "How many accounts do I have?", args.base)
    names = [e for e, _, _ in events]
    print(f"     events: {names}")
    tool_call = next((d for e, d, _ in events if e == "tool_call"), {})
    tool_result = next((d for e, d, _ in events if e == "tool_result"), {})
    answer = "".join(d["delta"] for e, d, _ in events if e == "text")
    check(bool(tool_call), f"the model called a tool ({tool_call.get('name')})")
    check(bool(tool_result) and not tool_result.get("is_error"), f"the tool ran without error: {tool_result.get('content', '')[:80]!r}")
    check(names[-1] == "done" and bool(answer.strip()), "a final answer was streamed and the turn is done")
    if not args.real_llm:
        check(tool_call.get("name") == "count_records", "llm-mock called count_records")
        check(tool_result.get("content", "") in answer, "the answer quotes the tool result")
    print(f"     {args.user}: tool result = {tool_result.get('content', '')[:120]!r}")

    # 2 -- incremental delivery through Traefik
    if not args.real_llm:
        slow = stream_turn(client, cid, "Answer slowly please", args.base)
        times = [t for e, _, t in slow if e == "text"]
        check(len(times) >= 8 and times[-1] - times[0] > 1.0, f"slow answer spans {times[-1] - times[0]:.1f}s (not delivered in one burst)")
        check(times[0] < times[-1] - 1.0, "the first words arrived while the answer was still being produced")

    # 3 -- persistence
    detail = client.get(f"/api/conversations/{cid}").json()
    roles = [m["role"] for m in detail["messages"]]
    check(roles[:4] == ["user", "assistant", "tool", "assistant"], f"conversation stored: {roles}")
    check(detail["title"].startswith("How many accounts"), "title taken from the first message")
    check(cid in [c["id"] for c in client.get("/api/conversations").json()], "conversation is listed")

    # 4 -- history replay
    follow = stream_turn(client, cid, "And what is the capital of France?", args.base)
    check(follow[-1][0] == "done", "a follow-up turn in the same conversation completes")

    # 5 -- isolation
    if args.other_user:
        other = sign_in(args.base, args.ca, args.other_user, args.password)
        check(other.get(f"/api/conversations/{cid}").status_code == 404, f"{args.other_user} gets 404 for {args.user}'s conversation")
        check(cid not in [c["id"] for c in other.get("/api/conversations").json()], "and does not see it in the list")
        other_conv = other.post("/api/conversations", json={}, headers=csrf).json()["id"]
        other_events = stream_turn(other, other_conv, "How many accounts do I have?", args.base)
        other_result = next((d for e, d, _ in other_events if e == "tool_result"), {}).get("content", "")
        print(f"     {args.other_user}: tool result = {other_result[:120]!r}")
        check(bool(other_result), f"{args.other_user} gets a tool result of their own")
        if not args.real_llm:
            check(other_result != tool_result.get("content"), "the two users see different data")
        other.post("/auth/logout", headers=csrf)

    # tokens never in anything the browser received
    blob = json.dumps(events) + json.dumps(detail)
    check(not _JWT.search(blob), "no token anywhere in the stream or the stored conversation")

    # 6 -- sign out
    client.post("/auth/logout", headers=csrf)
    check(client.get(f"/api/conversations/{cid}").status_code == 401, "after logout the API refuses the old cookie")

    print("\nCHAT TURN " + ("FAILED: " + "; ".join(_failures) if _failures else "OK"))
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
