"""Per-tool contract tests (CR-9).

Part 1 replays HTTP exchanges recorded from a live Siebel 26.x as an ordinary
user (tests/fixtures/siebel_26x, written by the puf_poc recorder). Each case
runs one tool through the registry against those exchanges and must produce
the recorded result. A request the recording does not contain fails the case,
so a change in what a tool asks Siebel shows up here too.

Part 2 checks the spec itself: descriptions only send the model to tools that
are enabled, settings named in descriptions exist, python handlers read
exactly the arguments their schema declares, and an unknown Business Object is
an error result for every tool that takes one.
"""

from __future__ import annotations

import inspect
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.schema_cache import SchemaCache
from mcp_siebel.siebel_client import SiebelClient
from mcp_siebel.tools import SessionContext, ToolRegistry, _resolve_handler

FIXTURES = Path(__file__).parent / "fixtures" / "siebel_26x"
SPEC = json.loads(
    (Path(__file__).parent.parent / "src" / "mcp_siebel" / "specs" / "tool_specs.json").read_text(encoding="utf-8")
)["tools"]
ENABLED = {name for name, entry in SPEC.items() if entry["enabled"]}

_CASES = json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))
_POOL = json.loads((FIXTURES / "exchanges.json").read_text(encoding="utf-8"))
BASE = _CASES["base_url"]
_BASE_PATH = urllib.parse.urlparse(BASE).path


def _key(method: str, path: str, query: dict[str, str], body: Any) -> str:
    return json.dumps([method, path, dict(sorted(query.items())), body], sort_keys=True)


_EXCHANGES = {_key(e["method"], e["path"], e["query"], e["body"]): e for e in _POOL["exchanges"]}


class _StaticToken:
    async def token(self) -> str:
        return "recorded"

    async def refresh(self) -> str:
        return "recorded"


def _replay(monkeypatch: pytest.MonkeyPatch, unmatched: list[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = urllib.parse.unquote(request.url.path)
        path = path[len(_BASE_PATH) :] if path.startswith(_BASE_PATH) else path
        body = json.loads(request.content) if request.content else None
        key = _key(request.method, path, dict(request.url.params.items()), body)
        exchange = _EXCHANGES.get(key)
        if exchange is None:
            unmatched.append(key)
            return httpx.Response(599, text="not in recording")
        headers = {"Content-Type": "application/json", **exchange.get("headers", {})}
        return httpx.Response(exchange["status"], text=exchange["response"], headers=headers)

    real_init = httpx.AsyncClient.__init__

    def patched(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = httpx.MockTransport(handler)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", patched)


def _session() -> SessionContext:
    client = SiebelClient(base_url=BASE, auth_mode="bearer", token_provider=_StaticToken())
    return SessionContext(session_id="contract", username="CABLE", client=client, cache=SchemaCache(client))


# --- Part 1: recorded Siebel responses --------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _CASES["cases"], ids=lambda c: c["case"])
async def test_recorded_contract(case: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    unmatched: list[str] = []
    _replay(monkeypatch, unmatched)
    reg = ToolRegistry(AppSettings(base_url=BASE))
    result = await reg.call(case["tool"], case["arguments"], _session())
    assert unmatched == [], f"requests not in the recording: {unmatched}"
    text = "".join(c.get("text", "") for c in result.get("content", []))
    assert bool(result.get("isError")) is case["result"]["isError"]
    assert text == case["result"]["text"]


def test_every_enabled_tool_has_a_recorded_case() -> None:
    covered = {c["tool"] for c in _CASES["cases"]}
    # calculate_date and get_signed_in_user never call Siebel and have their
    # own tests (test_calculate_date.py, test_get_signed_in_user.py).
    assert ENABLED - covered - {"calculate_date", "get_signed_in_user"} == set()


def test_recorded_counts_match_siebel() -> None:
    """Spot checks that the recording carries the numbers Siebel gave when it
    was made, so a renderer change that drops them fails loudly."""
    by_case = {c["case"]: c["result"]["text"] for c in _CASES["cases"]}
    assert "**73**" in by_case["count_records"]  # CABLE: 73 accounts in USA
    assert "ACCOUNT_STATUS" in by_case["describe_repository"]
    assert "OPTY_STATUS" in by_case["describe_repository_json"]
    assert "not REST-enabled" in by_case["error_bo_not_rest_enabled"]


# --- Part 2: the spec itself ------------------------------------------------


def _all_text(entry: dict[str, Any]) -> str:
    text = entry["description"]
    if isinstance(entry.get("text"), list):
        text += "\n" + "\n".join(entry["text"])
    return text


@pytest.mark.parametrize("name", sorted(ENABLED))
def test_description_only_points_to_enabled_tools(name: str) -> None:
    text = _all_text(SPEC[name])
    mentioned = {other for other in SPEC if other != name and re.search(rf"\b{re.escape(other)}\b", text)}
    assert mentioned <= ENABLED, f"{name} sends the model to disabled tools: {sorted(mentioned - ENABLED)}"


@pytest.mark.parametrize("name", sorted(SPEC))
def test_settings_named_in_description_exist(name: str) -> None:
    text = _all_text(SPEC[name])
    fields = set(AppSettings.model_fields)
    for env in re.findall(r"\bSIEBEL_[A-Z_]+\b", text):
        assert env.removeprefix("SIEBEL_").lower() in fields, f"{name}: unknown setting {env}"
    props = set(SPEC[name].get("input_schema", {}).get("properties", {}))
    for word in re.findall(r"\b[a-z]+(?:_[a-z0-9]+){2,}\b", text):
        if word in SPEC or word in props:
            continue
        assert word in fields, f"{name}: '{word}' is neither a tool, an argument nor a setting"


# Arguments that shared helpers read on the handler's behalf.
_HELPER_READS = {"business_object", "business_component"}


@pytest.mark.parametrize("name", sorted(n for n, e in SPEC.items() if e["kind"] == "python"))
def test_python_handler_reads_its_schema(name: str) -> None:
    entry = SPEC[name]
    source = inspect.getsource(_resolve_handler(entry["handler"]))
    reads = set(re.findall(r"args\[\"(\w+)\"\]", source)) | set(re.findall(r"args\.get\(\"(\w+)\"", source))
    props = set(entry.get("input_schema", {}).get("properties", {}))
    assert reads <= props | set(entry.get("bind") or {}), f"{name} reads undeclared {sorted(reads - props)}"
    unread = props - reads - _HELPER_READS
    assert unread == set(), f"{name} declares arguments its handler never reads: {sorted(unread)}"


def _minimal_args(entry: dict[str, Any]) -> dict[str, Any]:
    schema = entry.get("input_schema", {})
    dummies = {"string": "x", "integer": 1, "number": 1, "boolean": True, "object": {"Name": "x"}, "array": ["x"]}
    args: dict[str, Any] = {}
    for prop in schema.get("required", []):
        spec = schema["properties"][prop]
        kind = spec.get("type") or ("object" if prop == "data" else "string")  # data is a $ref'd object
        args[prop] = spec["enum"][0] if "enum" in spec else dummies[kind]
    args["business_object"] = "Nope"
    return args


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name", sorted(n for n, e in SPEC.items() if "business_object" in e.get("input_schema", {}).get("properties", {}))
)
async def test_unknown_business_object_is_an_error(name: str, tmp_path: Path) -> None:
    # Enable every tool in a copy of the spec so the disabled write tools are covered too.
    spec = json.loads(
        (Path(__file__).parent.parent / "src" / "mcp_siebel" / "specs" / "tool_specs.json").read_text(encoding="utf-8")
    )
    for entry in spec["tools"].values():
        entry["enabled"] = True
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    reg = ToolRegistry(AppSettings(tools_spec_path=str(path), tools_spec_watch=False))

    cache = AsyncMock()
    cache.resolve_business_object = AsyncMock(return_value=None)
    client = AsyncMock()
    session = SessionContext(session_id="s1", username="t", client=client, cache=cache)
    result = await reg.call(name, _minimal_args(SPEC[name]), session)
    text = result["content"][0]["text"]
    assert result.get("isError") is True, f"{name}: {text}"
    assert "available Business Objects" in text


def _model_facing_strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [s for item in node for s in _model_facing_strings(item)]
    if isinstance(node, dict):
        return [
            s
            for key, value in node.items()
            if key in ("description", "text") or isinstance(value, (dict, list))
            for s in _model_facing_strings(value)
        ]
    return []


def test_query_examples_use_placeholders() -> None:
    """A concrete field in an example ([Status] = 'Open') reads as a hint to the
    model, which then filters on it. Examples use [FIELD_NAME] = "VALUE"."""
    spec = json.loads(
        (Path(__file__).parent.parent / "src" / "mcp_siebel" / "specs" / "tool_specs.json").read_text(encoding="utf-8")
    )
    offenders = [
        s for s in _model_facing_strings(spec) if re.search(r"\[[A-Z][a-z][A-Za-z ]*\]|\b[A-Z][a-z]+:(?:asc|desc)\b", s)
    ]
    assert offenders == []
