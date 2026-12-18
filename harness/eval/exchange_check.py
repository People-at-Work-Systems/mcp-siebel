"""Token exchange is visible at the Siebel mock (host script; needs the docker CLI).

mcp-siebel never forwards the user's token to Siebel: it exchanges it for one
whose audience is the Siebel target client (K3, ``siebel-rest``). The mock logs
the audience of every token it introspects, so this script makes a tool call
through the MCP server as a test user and reads the mock's log for exactly that
window: every token seen must carry ``siebel-rest`` and none the MCP URL.

    make eval-edge
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

import eval_common as common

_COMPOSE = Path(__file__).resolve().parents[1] / "deploy" / "compose.yaml"


def main() -> int:
    time.sleep(1.5)  # the log filter has one-second resolution: stay clear of earlier checks
    started = dt.datetime.now(dt.UTC)
    session = common.McpSession(common.user_token("cable"))
    session.initialize()
    ok, text = session.call("count_records", {"business_object": "Account", "business_component": "Account"})
    if not ok:
        print(f"FAIL: the tool call failed: {text[:200]}")
        return 1
    time.sleep(1)
    logs = subprocess.run(
        ["docker", "compose", "-f", str(_COMPOSE), "logs", "--no-log-prefix", "--since", started.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "siebel-mock"],
        capture_output=True, text=True, check=True,
    ).stdout
    seen = [line for line in logs.splitlines() if "introspection ok: login=CABLE" in line]
    print(f"{len(seen)} introspected token(s) in the window, e.g.: {seen[0].split('INFO ')[-1] if seen else '-'}")
    problems = []
    if not seen:
        problems.append("the mock introspected no token for the tool call")
    problems += [f"the MCP audience reached Siebel: {line}" for line in seen if common.MCP_URL in line]
    problems += [f"not the Siebel audience: {line}" for line in seen if "siebel-rest" not in line]
    for problem in problems:
        print(f"FAIL: {problem}")
    print("\nEXCHANGE CHECK " + ("FAILED" if problems else "OK — Siebel only ever saw tokens for siebel-rest"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
