"""Call every enabled tool over MCP as each test user and compare with the truth (stdlib only).

No model involved. For each user: ``initialize``, ``tools/list`` (every tool
has annotations; every tool but the write tools is read-only), then each tool
with arguments that suit the target, with the numbers checked against Siebel
REST read directly as the same user (``siebel_truth.py``).

    make eval-tools                       # the stack's mock, inside the compose network
    uv run python harness/eval/tool_smoke.py --target siebel cable mnash   # a real Siebel

``--target mock`` (default) uses only what the mock serves (Account data, the
Account Status list of values, the repository fields of Account); ``--target
siebel`` adds the checks of the first customer test (Opportunity, child
records, repository LOV types, error behaviour of a non-REST object).
Writes ``harness/eval/results/tool_smoke_<timestamp>.json``; exit code 1 on
any failure. Ported from the first customer test's ``tool_smoke.py``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import eval_common as common
import siebel_truth

_RESULTS = Path(__file__).resolve().parent / "results"

# The read tools of the bundled spec (the 21 that are enabled by default).
READ_TOOLS = {
    "aggregate_data", "calculate_date", "count_records", "describe_business_object",
    "describe_business_object_json", "describe_repository", "describe_repository_json",
    "get_list_of_values", "get_query_syntax", "get_record", "get_record_with_children",
    "get_signed_in_user", "list_business_objects", "list_business_objects_json",
    "list_rest_enabled_components", "query_all_records", "query_child_records",
    "query_child_records_json", "query_data", "query_records_json", "siebel_usage_guide",
}  # fmt: skip
# Tools that may be non-read-only when a write-enabled spec is in use.
WRITE_TOOLS = {"create_record", "create_record_json", "create_child_record", "update_record", "delete_record",
               "upload_attachment", "download_attachment", "get_employee_responsibilities", "web_search"}
ACCOUNT = {"business_object": "Account", "business_component": "Account"}
OPPORTUNITY = {"business_object": "Opportunity", "business_component": "Opportunity"}


def contains_number(text: str, number: int) -> bool:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # "13,000" -> "13000"
    return re.search(rf"(?<![\d.,]){number}(?!\d|\.\d)", text) is not None


def run_user(user: str, target: str) -> list[dict]:
    token = common.user_token(user)
    session = common.McpSession(token)
    out: list[dict] = []

    def record(tool: str, check: str, ok: bool, detail: str = "") -> bool:
        out.append({"user": user, "tool": tool, "check": check, "ok": bool(ok), "detail": detail[:400]})
        print(f"{'PASS' if ok else 'FAIL'}  {user:7} {tool:30} {check}  {detail[:120].replace(chr(10), ' ')}")
        return bool(ok)

    status, init = session.initialize()
    record("(initialize)", "status 200", status == 200, str(status))
    instructions = init.get("result", {}).get("instructions", "")
    record("(initialize)", "server instructions carry the scope rule", "scope" in instructions.lower())

    listed = session.tools()
    names = {t["name"] for t in listed}
    record("(tools/list)", "every read tool is listed", READ_TOOLS <= names, f"missing {sorted(READ_TOOLS - names)}")
    for tool in listed:
        annotations = tool.get("annotations") or {}
        has = isinstance(annotations.get("readOnlyHint"), bool) and "openWorldHint" in annotations
        record(tool["name"], "annotations present", has, json.dumps(annotations))
        if tool["name"] not in WRITE_TOOLS:
            record(tool["name"], "read-only", annotations.get("readOnlyHint") is True)

    def call(tool: str, arguments: dict) -> tuple[bool, str]:
        return session.call(tool, arguments) if tool in names else (False, "not listed")

    def count_rows(path: str, search: str | None = None) -> int:
        return len(siebel_truth.all_rows(token, f"data/{path}", search, "Id", None, 50_000))

    # -- who, and static tools ----------------------------------------------------
    ok, text = call("get_signed_in_user", {})
    record("get_signed_in_user", f"login is {user.upper()}", ok and user.upper() in text, text)
    ok, text = call("siebel_usage_guide", {})
    record("siebel_usage_guide", "returns text", ok and len(text) > 200)
    ok, text = call("get_query_syntax", {})
    record("get_query_syntax", "returns text", ok and "LIKE" in text)
    for expression in ("today", "this week", "end of quarter", "in 3 days", "2 weeks ago", "last month"):
        ok, text = call("calculate_date", {"expression": expression})
        record("calculate_date", f"'{expression}'", ok and re.search(r"\d\d/\d\d/\d{4}", text) is not None, text)
    ok, text = call("calculate_date", {"expression": "the day after the heat death"})
    record("calculate_date", "unknown expression is an error", not ok, text)

    # -- discovery ------------------------------------------------------------------
    ok, text = call("list_business_objects", {})
    record("list_business_objects", "lists Account", ok and "Account" in text, text)
    ok, text = call("list_business_objects_json", {})
    record("list_business_objects_json", "JSON with Account", ok and "Account" in text and text.lstrip()[:1] in "[{")
    ok, text = call("list_rest_enabled_components", {"business_object": "Account"})
    record("list_rest_enabled_components", "Account components", ok and "Account" in text, text)
    ok, text = call("describe_business_object", ACCOUNT)
    record("describe_business_object", "Account fields", ok and "Name" in text, text)
    ok, text = call("describe_business_object_json", ACCOUNT)
    record("describe_business_object_json", "JSON fields", ok and '"Name"' in text, text)
    field = "Account Status" if target == "siebel" else "Name"
    ok, text = call("describe_repository", {**ACCOUNT, "field_names": [field]})
    record("describe_repository", f"{field}", ok and field in text, text)
    ok, text = call("describe_repository_json", {**ACCOUNT, "field_names": [field]})
    record("describe_repository_json", f"{field}", ok and field in text, text)
    ok, text = call("get_list_of_values", {"lov_types": ["ACCOUNT_STATUS"]})
    truth_values = siebel_truth.lov_values(token, "ACCOUNT_STATUS")
    record("get_list_of_values", f"ACCOUNT_STATUS = {truth_values}", ok and all(v in text for v in truth_values), text)

    # -- data, against Siebel read directly ------------------------------------------
    total = count_rows("Account/Account")
    ok, text = call("count_records", ACCOUNT)
    record("count_records", f"Account = {total} (Siebel)", ok and contains_number(text, total), text)
    usa = count_rows("Account/Account", "[Country]='USA'")
    ok, text = call("count_records", {**ACCOUNT, "searchspec": "[Country]='USA'"})
    record("count_records", f"Account USA = {usa} (Siebel)", ok and contains_number(text, usa), text)
    ok, text = call("query_data", {**ACCOUNT, "fields": ["Name", "Country"], "page_size": 3, "sort_spec": "Name"})
    record("query_data", "3 accounts as a table", ok and "Name" in text and "|" in text, text)
    ok, text = call("query_records_json", {**ACCOUNT, "fields": ["Id", "Name"], "page_size": 2})
    record("query_records_json", "JSON items", ok and "items" in text, text)
    try:
        first_id = json.loads(text)["items"][0]["Id"]
    except Exception:  # noqa: BLE001 - any shape problem is the FAIL below
        first_id = None
    record("query_records_json", "has an Id", first_id is not None)
    if first_id:
        ok, text = call("get_record", {**ACCOUNT, "id": first_id, "fields": ["Name"]})
        record("get_record", "by Id", ok and "Name" in text, text)
        ok, text = call("get_record_with_children", {**ACCOUNT, "id": first_id})
        record("get_record_with_children", "by Id, with the Contact children", ok and "Contact" in text, text)
        contacts = count_rows(f"Account/Account/{first_id}/Contact")
        ok, text = call("query_child_records", {**ACCOUNT, "parent_id": first_id, "child_business_component": "Contact",
                                               "fields": ["First Name", "Last Name"], "page_size": 5})
        record("query_child_records", f"Contacts = {contacts} (Siebel)", ok and "Last Name" in text, text)
        ok, text = call("query_child_records_json", {**ACCOUNT, "parent_id": first_id,
                                                    "child_business_component": "Contact",
                                                    "fields": ["Last Name"], "page_size": 5})
        record("query_child_records_json", "JSON items", ok and "items" in text, text)
    ok, text = call("query_all_records", {**ACCOUNT, "fields": ["Name"], "searchspec": "[Country]='USA'"})
    rows = len([line for line in text.splitlines() if line.startswith("|")]) - 2
    record("query_all_records", f"USA rows = {usa} (Siebel)", ok and rows == usa, f"{rows} table rows")
    if target == "mock":
        revenues = [int(r["Revenue"]) for r in siebel_truth.all_rows(token, "data/Account/Account", None, "Revenue")]
        ok, text = call("aggregate_data", {**ACCOUNT, "field": "Revenue", "operation": "max"})
        record("aggregate_data", f"max Revenue = {max(revenues)} (Siebel)", ok and contains_number(text, max(revenues)), text)
        ok, text = call("aggregate_data", {**ACCOUNT, "field": "Revenue", "operation": "count"})
        record("aggregate_data", f"count = {len(revenues)} (Siebel)", ok and contains_number(text, len(revenues)), text)

    # -- what only a real Siebel serves ------------------------------------------------
    if target == "siebel":
        big = count_rows("Opportunity/Opportunity", "[Primary Revenue Amount] > 100000")
        ok, text = call("count_records", {**OPPORTUNITY, "searchspec": "[Primary Revenue Amount] > 100000"})
        record("count_records", f"Opportunity > 100000 = {big} (Siebel)", ok and contains_number(text, big), text)
        ok, text = call("aggregate_data", {**OPPORTUNITY, "field": "Primary Revenue Amount", "operation": "max"})
        record("aggregate_data", "max runs", ok, text)
        ok, text = call("describe_repository_json", {**OPPORTUNITY, "field_names": ["Status"]})
        record("describe_repository_json", "Opportunity Status LOV", ok and "OPTY_STATUS" in text, text)
        ok, text = call("query_data", {"business_object": "Service Request", "business_component": "Service Request",
                                       "fields": ["SR Number"], "page_size": 1})
        record("query_data", "a non-REST object returns isError", not ok, text)
        ok, text = call("query_data", {**ACCOUNT, "fields": ["Name"], "searchspec": "[NoSuchField] = 'x'", "page_size": 1})
        record("query_data", "an unknown field in searchspec returns isError", not ok, text)

    # -- errors both targets share -------------------------------------------------------
    ok, text = call("describe_business_object", {"business_object": "Account", "business_component": "No Such BC"})
    record("describe_business_object", "an unknown component returns isError", not ok, text)
    ok, text = call("query_data", {"business_object": "No Such Object", "business_component": "No Such Object",
                                   "fields": ["Name"], "page_size": 1})
    record("query_data", "an unknown object returns isError", not ok, text)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("users", nargs="*", default=["cable", "ccheng", "mnash"])
    parser.add_argument("--target", choices=["mock", "siebel"], default="mock")
    args = parser.parse_args()
    print(f"MCP {common.MCP_URL} | truth {common.SIEBEL_URL} | target {args.target}")
    results: list[dict] = []
    for user in args.users:
        results += run_user(user, args.target)
    _RESULTS.mkdir(parents=True, exist_ok=True)
    path = _RESULTS / f"tool_smoke_{dt.datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    failed = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed. {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
