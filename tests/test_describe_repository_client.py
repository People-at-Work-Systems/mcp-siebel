"""SiebelClient.describe_repository_bc on Siebel 26.x (CR-6).

The 0.2.3 paths (/workspace/MAIN/BO/<bo>/BC/<bc>/fields and the Repository
Business Object via the data API) both fail on 26.x, for every user. The
repository resource API (/workspace/<ws>/Business Component/<bc>/Field) works
with the workspace scope and carries each field's LOV type.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcp_siebel.siebel_client import SiebelClient, SiebelError

_ROW = {
    "Name": "Account Status",
    "Type": "DTYPE_TEXT",
    "Text Length": "24",
    "Required": "N",
    "Read Only": "N",
    "Calculated": "N",
    "Pre Default Value": 'Expr: "LookupValue(""ACCOUNT_STATUS"",""Active"")"',
    "Post Default Value": "",
    "PickList Type Value": "ACCOUNT_STATUS",
    "PickList": "PickList Account Status",
    "Join": "S_ORG_EXT",
    "Link": [],
}


def _client(responder) -> tuple[SiebelClient, list[tuple[str, str, dict[str, str]]]]:
    client = SiebelClient(base_url="https://siebel.test/siebel/v1.0", auth_mode="sso", sso_username="u")
    calls: list[tuple[str, str, dict[str, str]]] = []

    async def fake_request(method: str, path: str, body: Any = None, query_params: dict[str, str] | None = None):
        calls.append((method, path, dict(query_params or {})))
        return responder(path, query_params or {})

    client._request = fake_request  # type: ignore[method-assign]
    return client, calls


@pytest.mark.asyncio
async def test_repository_resource_api_is_used_and_mapped() -> None:
    client, calls = _client(lambda path, q: {"items": [_ROW]})
    rows = await client.describe_repository_bc("Account", "Account", ["Account Status"])
    assert rows == [
        {
            "Name": "Account Status",
            "Type": "DTYPE_TEXT",
            "Length": "24",
            "Required": "N",
            "ReadOnly": "N",
            "Calculated": "N",
            "PreDefaultValue": 'Expr: "LookupValue(""ACCOUNT_STATUS"",""Active"")"',
            "PostDefaultValue": "",
            "LOVType": "ACCOUNT_STATUS",
            "PickList": "PickList Account Status",
            "JoinName": "S_ORG_EXT",
        }
    ]
    method, path, query = calls[0]
    assert (method, path) == ("GET", "/workspace/MAIN/Business Component/Account/Field")
    assert query["searchspec"] == "[Inactive]='N' AND ([Name]='Account Status')"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_workspace_name_comes_from_the_client() -> None:
    client, calls = _client(lambda path, q: {"items": [_ROW]})
    client.repository_workspace = "dev_ws"
    await client.describe_repository_bc("Account", "Account")
    assert calls[0][1].startswith("/workspace/dev_ws/")


@pytest.mark.asyncio
async def test_pages_until_a_short_page() -> None:
    def responder(path: str, q: dict[str, str]) -> dict[str, Any]:
        start = int(q["StartRowNum"])
        return {"items": [dict(_ROW, Name=f"F{start + i}") for i in range(100 if start < 200 else 7)]}

    client, calls = _client(responder)
    rows = await client.describe_repository_bc("Account", "Account")
    assert len(rows) == 207
    assert [c[2]["StartRowNum"] for c in calls] == ["0", "100", "200"]


@pytest.mark.asyncio
async def test_404_means_no_fields() -> None:
    def responder(path: str, q: dict[str, str]) -> dict[str, Any]:
        raise SiebelError("no rows", 404, "There is no data for the requested resource")

    client, calls = _client(responder)
    assert await client.describe_repository_bc("Account", "Account", ["Nope"]) == []
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_all_paths_failing_raises() -> None:
    def responder(path: str, q: dict[str, str]) -> dict[str, Any]:
        raise SiebelError("boom", 500, "{}")

    client, calls = _client(responder)
    with pytest.raises(SiebelError):
        await client.describe_repository_bc("Account", "Account")
    # new path, both old workspace spellings, the data-API fallback
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_old_path_still_used_when_new_one_fails() -> None:
    def responder(path: str, q: dict[str, str]) -> dict[str, Any]:
        if "Business Component" in path:
            raise SiebelError("no such resource", 500, "{}")
        return {"items": [{"Name": "Old", "LOVType": "X"}]}

    client, _calls = _client(responder)
    assert await client.describe_repository_bc("Account", "Account") == [{"Name": "Old", "LOVType": "X"}]
