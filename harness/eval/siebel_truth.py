"""Ask Siebel REST directly, as a user — the ground truth for the evaluation (stdlib only).

No mcp-siebel, no model in between: the same user, the same token path (the
example realm's ``eval-direct`` client; Siebel — or the mock — introspects it
at Keycloak). Numbers from here are what the tools and the chat must agree
with.

Against the stack's mock (reachable only inside the compose network):

    make eval-truth ARGS='cable Account/Account --count'

Against another Siebel REST base (``EVAL_SIEBEL_URL``), from anywhere that
can reach it:

    uv run python harness/eval/siebel_truth.py cable Account/Account --search "[Country]='USA'" --count --show 5
    uv run python harness/eval/siebel_truth.py cable Account/Account --group Country
    uv run python harness/eval/siebel_truth.py cable --lov ACCOUNT_STATUS

Ported from the first customer test's ``siebel_truth.py`` (see harness/README.md).
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import eval_common as common


def get(token: str, path: str, params: dict[str, str]) -> dict[str, Any]:
    url = f"{common.SIEBEL_URL}/{urllib.parse.quote(path)}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, context=common.CTX, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # Siebel answers 404 for "no rows"
            return {"items": []}
        raise SystemExit(f"HTTP {exc.code} {url}\n{exc.read().decode('utf-8', 'replace')[:500]}") from exc


def all_rows(token: str, path: str, search: str | None = None, fields: str | None = None,
             sort: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start = 0
    while len(rows) < limit:
        params = {"PageSize": "100", "StartRowNum": str(start), "uniformresponse": "y"}
        if search:
            params["searchspec"] = search
        if fields:
            params["fields"] = fields
        if sort:
            params["sortspec"] = sort
        page = get(token, path, params).get("items", [])
        rows += page
        if len(page) < 100:
            break
        start += 100
    return rows[:limit]


def lov_values(token: str, lov_type: str) -> list[str]:
    body = {"body": {"ListsTopElementQuery": {
        "MessageId": "", "MessageType": "Integration Object", "IntObjectName": "List Query",
        "IntObjectFormat": "Siebel Hierarchical",
        "ListOfList Query": {"List": [{"Active": "Y", "Language Code": "ENU", "Type": lov_type}]}}}}
    request = urllib.request.Request(
        f"{common.SIEBEL_URL}/service/EAILOVService/GetListOfValues?uniformresponse=Y",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, context=common.CTX, timeout=60) as response:
        lists = json.load(response)["ListsTopElementResult"]["List"]
    return [v["Display Value"] for entry in lists for v in entry.get("List Value", [])]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("user")
    parser.add_argument("path", nargs="?", help="business object/component, e.g. Account/Account")
    parser.add_argument("--search")
    parser.add_argument("--fields")
    parser.add_argument("--sort")
    parser.add_argument("--count", action="store_true")
    parser.add_argument("--group", help="count rows per value of this field")
    parser.add_argument("--show", type=int, default=0, help="print the first N rows")
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument("--lov", help="list-of-values type, via EAILOVService")
    args = parser.parse_args()

    token = common.user_token(args.user)
    if args.lov:
        print("\n".join(lov_values(token, args.lov)))
        return 0
    if not args.path:
        parser.error("a path is needed (or --lov)")
    fields = args.fields
    if args.group and fields and args.group not in fields.split(","):
        fields += "," + args.group
    rows = all_rows(token, "data/" + args.path, args.search, fields or args.group, args.sort, args.limit)
    if args.count:
        print(f"count: {len(rows)}")
    if args.group:
        for value, number in collections.Counter(str(r.get(args.group, "")) for r in rows).most_common():
            print(f"  {value or '(empty)'}: {number}")
    keep = (fields or "").split(",") if fields else None
    for row in rows[: args.show]:
        print("  " + " | ".join(str(row.get(f, "")) for f in keep) if keep else json.dumps(row)[:300])
    return 0


if __name__ == "__main__":
    sys.exit(main())
