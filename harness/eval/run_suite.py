"""Run the evaluation prompt suites through the harness as each test user.

For every user: sign in through the harness's real login (the redirects to
Keycloak and the login form of the example realm — test realm only, no
backdoor in the harness), then for every prompt open a **fresh conversation**,
send it, follow the streamed events, answer confirmations (decline by default;
approve with ``--auto-approve`` or ``"approve": true`` in the prompt), apply
the per-turn checks of ``suite_checks.py`` and write a JSON report.

    set -a; . harness/deploy/.env; set +a
    uv run python harness/eval/run_suite.py --suite en --smoke      # the llm-mock subset
    uv run python harness/eval/run_suite.py --suite de --users cable --only D02,D13
    uv run python harness/eval/run_suite.py --suite en              # full: a real Siebel and a real model

The report goes to ``harness/eval/results/`` (git-ignored). Exit code 1 when
any turn has a problem. The harness limits requests per minute per user
(default 20); the runner keeps below it (``--max-per-minute``) so a failure is
never the rate limiter.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from bff_login_check import _keycloak_login  # noqa: PLC2701
from suite_checks import Event, check_turn, executed_tools, final_answer, load_suite, select

_HERE = Path(__file__).resolve().parent
_DEFAULT_CA = _HERE.parent / "deploy" / "certs" / "rootCA.pem"
_COOKIE = "__Host-harness_session"


def sign_in(base: str, ca: str, user: str, password: str) -> httpx.Client:
    client = httpx.Client(
        verify=ssl.create_default_context(cafile=ca), timeout=120, follow_redirects=False, base_url=base
    )
    location = client.get("/auth/login").headers["location"]
    sign = _keycloak_login(client, client.get(location), user, password)
    done = client.get(sign.headers["location"])
    if done.status_code != 302 or not client.cookies.get(_COOKIE):
        raise RuntimeError(f"sign-in as {user} did not produce a session")
    return client


class Pacer:
    """Keeps a user's request rate under the harness's per-minute limit."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute, self.sent = per_minute, []  # type: int, list[float]

    def wait(self) -> None:
        now = time.monotonic()
        self.sent = [t for t in self.sent if now - t < 60]
        if len(self.sent) >= self.per_minute:
            time.sleep(60 - (now - self.sent[0]) + 0.5)
        self.sent.append(time.monotonic())


def run_turn(client: httpx.Client, base: str, text: str, approve: bool) -> tuple[list[Event], int, float]:
    """One prompt in a fresh conversation → (events, confirmations answered, seconds)."""
    headers = {"X-CSRF-Protection": "1", "Origin": base}
    created = client.post("/api/conversations", json={}, headers=headers)
    created.raise_for_status()
    cid = created.json()["id"]
    events: list[Event] = []
    confirmations = 0
    started = time.monotonic()
    with client.stream(
        "POST", f"/api/conversations/{cid}/messages", json={"content": text}, headers=headers
    ) as response:
        if response.status_code != 200:
            response.read()
            return [("error", {"code": f"http_{response.status_code}", "message": response.text[:200]})], 0, 0.0
        event = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                events.append((event, data))
                if event == "confirmation_required":
                    confirmations += 1
                    client.post(
                        f"/api/conversations/{cid}/confirmations/{data['id']}",
                        json={"approve": approve},
                        headers=headers,
                    ).raise_for_status()
    return events, confirmations, round(time.monotonic() - started, 1)


def _trim(events: list[Event], limit: int = 2000) -> list[dict[str, Any]]:
    out = []
    for name, data in events:
        data = dict(data)
        if isinstance(data.get("content"), str) and len(data["content"]) > limit:
            data["content"] = data["content"][:limit] + " …"
        out.append({"event": name, **data})
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", default="en", help="en, de, a path to a suite file, or a comma list (en,de)")
    parser.add_argument("--users", default="", help="comma list; overrides the suite's users")
    parser.add_argument("--only", default="", help="comma list of prompt ids")
    parser.add_argument("--smoke", action="store_true", help="only the prompts marked smoke (meaningful with the mock)")
    parser.add_argument("--auto-approve", action="store_true", help="approve every confirmation (default: decline)")
    parser.add_argument("--throttle", type=float, default=None, help="seconds between prompts (suite default; 0 = off)")
    parser.add_argument("--max-per-minute", type=int, default=18)
    parser.add_argument("--password", default=os.environ.get("KC_SAMPLE_PASSWORD", ""))
    parser.add_argument("--base", default="https://chat.localhost")
    parser.add_argument("--ca", default=str(_DEFAULT_CA))
    parser.add_argument("--report-dir", default=str(_HERE / "results"))
    args = parser.parse_args()
    if not args.password:
        parser.error("no password: pass --password or set KC_SAMPLE_PASSWORD")

    # Several suites run in ONE process per user, so the pacing below covers all of them
    # (the harness limits requests per minute per user, whichever suite they come from).
    suites = []
    for name in args.suite.split(","):
        path = Path(name) if name.endswith(".json") else _HERE / "suites" / f"{name}.json"
        suite = load_suite(path)
        suites.append((path, suite, select(suite, args.only, args.smoke)))
    users = args.users.split(",") if args.users else suites[0][1]["users"]
    pause_user = 0 if args.smoke else suites[0][1]["throttle"]["between_users_seconds"]
    print(f"suites {', '.join(p.name for p, _, _ in suites)}: {sum(len(x) for _, _, x in suites)} prompts x "
          f"{len(users)} users{' (smoke subset)' if args.smoke else ''}", flush=True)

    report: list[dict[str, Any]] = []
    failing = 0
    for index, user in enumerate(users):
        if index and pause_user:
            time.sleep(pause_user)
        try:
            client = sign_in(args.base, args.ca, user, args.password)
        except Exception as exc:  # noqa: BLE001 - report and go on with the next user
            print(f"[FAIL] {user}: sign-in: {exc}")
            report.append({"user": user, "sign_in_error": str(exc)})
            failing += 1
            continue
        me = client.get("/api/me").json()
        print(f"== {user}: siebel login {me.get('siebel_login')}, roles {me.get('roles')}", flush=True)
        pacer = Pacer(args.max_per_minute)
        first = True
        for path, suite, prompts in suites:
            pause = args.throttle if args.throttle is not None else (0 if args.smoke else suite["throttle"]["between_prompts_seconds"])
            for prompt in prompts:
                if not first and pause:
                    time.sleep(pause)
                first = False
                pacer.wait()
                try:
                    events, confirmations, seconds = run_turn(
                        client, args.base, prompt["text"], args.auto_approve or bool(prompt.get("approve"))
                    )
                    problems = check_turn(prompt, events, suite.get("language", ""))
                except Exception as exc:  # noqa: BLE001
                    events, confirmations, seconds, problems = [], 0, 0.0, [f"runner: {exc}"]
                failing += bool(problems)
                ran = executed_tools(events)
                stopped = ",".join(d.get("code", "") for e, d in events if e == "error")
                print(f"[{'FAIL' if problems else 'PASS'}] {user:7} {prompt['id']:4} {seconds:5}s "
                      f"tools={','.join(ran) or '-'} confirmations={confirmations}"
                      + (f" stopped={stopped}" if stopped else ""))
                for problem in problems:
                    print(f"        - {problem}")
                report.append({
                    "suite": path.name, "user": user, "siebel_login": me.get("siebel_login"), "prompt": prompt["id"],
                    "text": prompt["text"], "problems": problems, "tools": ran, "confirmations": confirmations,
                    "seconds": seconds, "answer": final_answer(events), "events": _trim(events),
                })
        client.post("/auth/logout", headers={"X-CSRF-Protection": "1", "Origin": args.base})

    Path(args.report_dir).mkdir(parents=True, exist_ok=True)
    stem = "_".join(p.stem for p, _, _ in suites)
    out = Path(args.report_dir) / time.strftime(f"suite_{stem}{'_smoke' if args.smoke else ''}_%Y%m%d_%H%M%S.json")
    out.write_text(json.dumps({"suites": [p.name for p, _, _ in suites], "smoke": args.smoke, "failing": failing,
                               "results": report}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{failing} failing of {len(report)} turns. Report: {out}")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
