"""The oauth2-mode HTTP surface end to end (WP7 Discovery / Eingangsprüfung /
UnifiedCRM-Vertrag / Parallele Nutzer / Lifecycle).

The whole module runs against one reloaded ``http_server`` in oauth2 mode
(fresh RSA keypair, fake JWKS on the verifier, a fake upstream for the token
exchange and Siebel). Test traffic rides the real ASGI app through
``ASGITransport`` — the streamable path uses the SDK client exactly like a
real MCP client. The fixture reloads the module back to the default
(sso_header) mode afterwards so later test modules see the 0.2.2 surface.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import jwt as pyjwt
import pytest

import mcp_siebel.http_server as http_server

from .fakes.idp import (
    TEST_ISSUER,
    TEST_MCP_AUDIENCE,
    TEST_SIEBEL_AUDIENCE,
    jwks_for,
    make_keypair,
    mint_token,
)

_REAL_ASYNC_CLIENT = httpx.AsyncClient
pytestmark = pytest.mark.asyncio

SIEBEL_BASE = "https://siebel.test.example/siebel/v1.0"


def _auth_config(publish: bool = True) -> dict:
    return {
        "version": 1,
        "environment": "dev",
        "mode": "oauth2",
        "oauth2": {
            "issuer": TEST_ISSUER,
            "inbound": {
                "token_header": "Authorization",
                "audience": TEST_MCP_AUDIENCE,
                "required_scopes": ["mcp:siebel"],
                "publish_resource_metadata": publish,
            },
            "downstream": {
                "strategy": "token_exchange",
                "client_id": "mcp-siebel",
                "client_secret_env": "TEST_SECRET",
                "audience": TEST_SIEBEL_AUDIENCE,
            },
            "identity": {"login_claim": "preferred_username"},
        },
    }


class FakeUpstream:
    """IdP token endpoint + Siebel REST, with per-subject visibility."""

    def __init__(self, key) -> None:
        self.key = key
        self.exchange_calls = 0
        self.exchange_subjects: list[str] = []
        # (method, path, bearer subject) of every Siebel request
        self.siebel_requests: list[tuple[str, str, str | None]] = []

    def mint_siebel(self, subject: str) -> str:
        now = int(time.time())
        return pyjwt.encode(
            {
                "iss": TEST_ISSUER,
                "sub": subject,
                "aud": TEST_SIEBEL_AUDIENCE,
                "exp": now + 300,
                "iat": now,
                "typ": "Bearer",
            },
            self.key,
            algorithm="RS256",
        )

    async def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/protocol/openid-connect/certs"):
            return httpx.Response(200, json=jwks_for(self.key))
        if url.endswith("/protocol/openid-connect/token"):
            self.exchange_calls += 1
            form = parse_qs(request.content.decode("utf-8"))
            subject = pyjwt.decode(form["subject_token"][0], options={"verify_signature": False})["sub"]
            self.exchange_subjects.append(subject)
            return httpx.Response(200, json={"access_token": self.mint_siebel(subject), "expires_in": 120})
        # -- Siebel REST -------------------------------------------------------
        auth = request.headers.get("authorization", "")
        sub = None
        if auth.startswith("Bearer "):
            sub = pyjwt.decode(auth[7:], options={"verify_signature": False})["sub"]
        path = url.split("/siebel/v1.0", 1)[-1].split("?")[0]
        self.siebel_requests.append((request.method, path, sub))
        if path == "/data/describe":
            return httpx.Response(
                200, json={"paths": {"/data/Account/describe": {}, "/data/Employee ERM/describe": {}}}
            )
        if path == "/data/Account/Account":
            if sub == "user-a-sub":
                return httpx.Response(200, json={"items": [{"Id": "X1", "Name": "Record-X"}]})
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404, json={"error": "not found"})


def _reload_oauth2(monkeypatch: pytest.MonkeyPatch, tmp_path, publish: bool = True):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"auth": _auth_config(publish)}))
    monkeypatch.setenv("SIEBEL_CONFIG", str(config_path))
    monkeypatch.delenv("SIEBEL_SSO_DEV_USER", raising=False)  # oauth2 mode forbids the dev user
    monkeypatch.setenv("TEST_SECRET", "upstream-secret")
    monkeypatch.setenv("SIEBEL_BASE_URL", SIEBEL_BASE)
    monkeypatch.delenv("MCP_API_TOKEN", raising=False)
    monkeypatch.delenv("SIEBEL_API_TOKEN", raising=False)
    monkeypatch.setenv("SIEBEL_MCP_MODE", "standalone")
    return importlib.reload(http_server)


@pytest.fixture(scope="module")
def monkeypatch_module():
    """A module-scoped MonkeyPatch (pytest's builtin is function-scoped)."""
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.fixture(scope="module")
def oauth2(request, tmp_path_factory, monkeypatch_module) -> SimpleNamespace:
    """The oauth2-mode module + helpers; restored to sso mode afterwards."""
    key = make_keypair()
    tmp = tmp_path_factory.mktemp("oauth2")
    mp = monkeypatch_module
    hs = _reload_oauth2(mp, tmp, publish=True)
    assert hs._IS_OAUTH2 and hs._verifier is not None

    async def fake_fetch_jwks(*, force: bool = False):
        return jwks_for(key)

    hs._verifier._fetch_jwks = fake_fetch_jwks  # type: ignore[method-assign]
    upstream = FakeUpstream(key)

    def client_factory(*args: object, **kwargs: object) -> httpx.AsyncClient:
        return _REAL_ASYNC_CLIENT(*args, **{**kwargs, "transport": httpx.MockTransport(upstream.handler)})  # type: ignore[arg-type]

    mp.setattr(httpx, "AsyncClient", client_factory)
    yield SimpleNamespace(hs=hs, key=key, upstream=upstream, mint=mint_token)
    mp.undo()
    importlib.reload(http_server)  # back to the default (sso_header) surface


def _token(key, subject: str = "user-a-sub") -> str:
    return mint_token(key, subject=subject)


def _client(hs) -> httpx.AsyncClient:
    """Test traffic against the ASGI app (real client — app traffic never
    reaches the patched upstream httpx)."""
    return _REAL_ASYNC_CLIENT(transport=httpx.ASGITransport(app=hs.app), base_url="http://testserver")


async def test_mcp_without_token_gets_401_challenge(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        response = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert response.status_code == 401
        challenge = response.headers.get("www-authenticate", "")
        assert "resource_metadata" in challenge
        assert "/.well-known/oauth-protected-resource" in challenge


async def test_rest_without_token_is_401_and_mcp_api_token_alone_fails(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        assert (await client.get("/tools")).status_code == 401
        response = await client.get("/tools", headers={"Authorization": "Bearer some-shared-api-token"})
        assert response.status_code == 401


async def test_rest_with_valid_token_lists_tools(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        response = await client.get(
            "/tools", headers={"Authorization": f"Bearer {_token(oauth2.key)}"}
        )
        assert response.status_code == 200
        body = response.json()
        names = {t["name"] for t in body["tools"]}
        assert "query_data" in names
        assert "spec_version" in body


async def test_rejected_tokens_never_reach_siebel(oauth2) -> None:
    """Wrong audience and forged identity headers: 401/ignored, no Siebel call."""
    hs = oauth2.hs
    wrong_audience = mint_token(oauth2.key, audience="https://other.example/api")
    async with _client(hs) as client:
        assert (
            await client.get("/tools", headers={"Authorization": f"Bearer {wrong_audience}"})
        ).status_code == 401
        # A forged SSO identity header is worthless in oauth2 mode.
        response = await client.get(
            "/tools",
            headers={"Authorization": f"Bearer {_token(oauth2.key)}", "SBL_USER": "someone-else"},
        )
        assert response.status_code == 200
    assert oauth2.upstream.siebel_requests == []


async def test_legacy_sse_not_served_in_oauth2(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        assert (await client.get("/sse")).status_code == 404
        assert (await client.post("/messages/abc", json={})).status_code == 404


async def test_protected_resource_metadata_document(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        response = await client.get("/.well-known/oauth-protected-resource/mcp")
        assert response.status_code == 200
        doc = response.json()
        assert doc["resource"] == TEST_MCP_AUDIENCE
        assert doc["authorization_servers"] == [TEST_ISSUER]


async def test_health_reports_auth_mode_and_environment(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        body = (await client.get("/health")).json()
        assert body["auth_mode"] == "oauth2"
        assert body["environment"] == "dev"


# --------------------------------------------------------------------------- #
# Host-application contract (request/response shape unchanged from 0.2.2)
# --------------------------------------------------------------------------- #


async def test_contract_session_and_followup_call(oauth2) -> None:
    """POST /tools/{session_tool} with empty arguments + Bearer creates a
    session bound to the principal; follow-up calls carry the same shape;
    the Siebel request runs as the token's person."""
    hs, upstream = oauth2.hs, oauth2.upstream
    token_a = _token(oauth2.key)
    headers = {"Authorization": f"Bearer {token_a}"}
    async with _client(hs) as client:
        auth_response = await client.post(
            f"/tools/{hs.registry.session_tool_name}",
            json={"arguments": {}},
            headers=headers,
        )
        assert auth_response.status_code == 200
        result = auth_response.json()
        session_id = result.get("session_id")
        assert session_id
        assert "content" in result
        # The session tool result never contains credentials or a technical login.
        assert "password" not in json.dumps(result).lower()

        query_response = await client.post(
            "/tools/query_records_json",
            json={
                "session_id": session_id,
                "arguments": {"business_object": "Account", "business_component": "Account"},
            },
            headers=headers,
        )
        assert query_response.status_code == 200
        # The data call reached Siebel under the exchanged personal token.
        data_calls = [r for r in upstream.siebel_requests if r[1] == "/data/Account/Account"]
        assert data_calls and data_calls[-1][2] == "user-a-sub"
        assert upstream.exchange_subjects == ["user-a-sub"]


async def test_contract_foreign_session_answers_like_unknown(oauth2) -> None:
    """B with A's session id gets exactly the answer an unknown session gets —
    no existence or identity disclosure."""
    hs = oauth2.hs
    async with _client(hs) as client:
        a_headers = {"Authorization": f"Bearer {_token(oauth2.key)}"}
        b_headers = {"Authorization": f"Bearer {_token(oauth2.key, 'user-b-sub')}"}
        session_id = (
            await client.post(
                f"/tools/{hs.registry.session_tool_name}", json={"arguments": {}}, headers=a_headers
            )
        ).json()["session_id"]
        foreign = (
            await client.post(
                "/tools/query_records_json",
                json={
                    "session_id": session_id,
                    "arguments": {"business_object": "Account", "business_component": "Account"},
                },
                headers=b_headers,
            )
        ).json()
        unknown = (
            await client.post(
                "/tools/query_records_json",
                json={
                    "session_id": "no-such-session",
                    "arguments": {"business_object": "Account", "business_component": "Account"},
                },
                headers=b_headers,
            )
        ).json()
        assert foreign == unknown
        assert foreign.get("isError") is True


async def test_contract_credentials_rejected_in_oauth2(oauth2) -> None:
    hs = oauth2.hs
    headers = {"Authorization": f"Bearer {_token(oauth2.key)}"}
    async with _client(hs) as client:
        # /sessions with username/password → 422.
        response = await client.post("/sessions", json={"username": "u", "password": "p"}, headers=headers)
        assert response.status_code == 422
        # The session tool with identity arguments → registry rejects unknown args.
        response = await client.post(
            f"/tools/{hs.registry.session_tool_name}",
            json={"arguments": {"username": "u", "password": "p"}},
            headers=headers,
        )
        body = response.json()
        assert body.get("isError") is True
        assert "Invalid arguments" in body["content"][0]["text"]


async def test_session_state_endpoint_owner_only(oauth2) -> None:
    hs = oauth2.hs
    async with _client(hs) as client:
        a_headers = {"Authorization": f"Bearer {_token(oauth2.key)}"}
        b_headers = {"Authorization": f"Bearer {_token(oauth2.key, 'user-b-sub')}"}
        session_id = (
            await client.post("/sessions", json={}, headers=a_headers)
        ).json()["session_id"]
        assert (await client.get(f"/sessions/{session_id}", headers=a_headers)).status_code == 200
        assert (await client.get(f"/sessions/{session_id}", headers=b_headers)).status_code == 404


# --------------------------------------------------------------------------- #
# Parallele Nutzer: visibility stays personal, caches and tokens included
# --------------------------------------------------------------------------- #


async def test_parallel_users_keep_personal_visibility(oauth2) -> None:
    """A and B call the same query concurrently and alternatingly; each gets
    their own records even after the schema/data caches filled, and every
    Siebel request carries the right person's token."""
    hs, upstream = oauth2.hs, oauth2.upstream
    token_a, token_b = _token(oauth2.key), _token(oauth2.key, "user-b-sub")
    args = {"business_object": "Account", "business_component": "Account"}

    async def call(client: httpx.AsyncClient, token: str, session_id: str) -> str:
        response = await client.post(
            "/tools/query_records_json",
            json={"session_id": session_id, "arguments": args},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        return response.json()["content"][0]["text"]

    async with _client(hs) as client:
        # Establish both sessions (empty-argument session tool).
        session_ids: dict[str, str] = {}
        for token, who in ((token_a, "a"), (token_b, "b")):
            response = await client.post(
                f"/tools/{hs.registry.session_tool_name}",
                json={"arguments": {}},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200
            session_ids[who] = response.json()["session_id"]

        # Concurrent first calls, then alternating repeats with filled caches.
        first = await asyncio.gather(call(client, token_a, session_ids["a"]), call(client, token_b, session_ids["b"]))
        assert "Record-X" in first[0]
        assert "Record-X" not in first[1]
        again = await asyncio.gather(call(client, token_b, session_ids["b"]), call(client, token_a, session_ids["a"]))
        assert "Record-X" not in again[0]
        assert "Record-X" in again[1]

    data_calls = [r for r in upstream.siebel_requests if r[1] == "/data/Account/Account"]
    assert {call[2] for call in data_calls} == {"user-a-sub", "user-b-sub"}
    # Both persons got their own exchanged Siebel token.
    assert set(upstream.exchange_subjects) == {"user-a-sub", "user-b-sub"}


# --------------------------------------------------------------------------- #
# Streamable HTTP: the SDK client path, principal binding, DELETE eviction
# --------------------------------------------------------------------------- #


@asynccontextmanager
async def _fresh_streamable(hs):
    """A fresh StreamableHTTPSessionManager for one test — the SDK forbids
    reusing an instance after its run() completed (a process runs it once), and
    the run() context must be entered and exited by the same task, so it lives
    inside the test body. The route reads the manager from the module at
    request time, so swapping the module attribute is enough."""
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    fresh = StreamableHTTPSessionManager(app=hs._mcp, json_response=False)
    previous = hs._streamable_manager
    hs._streamable_manager = fresh
    try:
        async with fresh.run():
            yield
    finally:
        hs._streamable_manager = previous


async def test_streamable_full_path_with_sdk_client(oauth2) -> None:
    """The whole MCP flow over Streamable HTTP with the real SDK client:
    initialize → tools/list → a data tool call, running as the token's person."""
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    hs, upstream = oauth2.hs, oauth2.upstream
    token = _token(oauth2.key)
    async with _fresh_streamable(hs), streamable_http_client(
            "http://testserver/mcp",
            http_client=httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=hs.app),
                headers={"Authorization": f"Bearer {token}"},
            ),
        ) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.server_info.name == "siebel-crm"
                tools = await session.list_tools()
                names = {t.name for t in tools.tools}
                assert "query_data" in names
                # The session tool takes no arguments in oauth2 mode.
                auth_tool = next(t for t in tools.tools if t.name == hs.registry.session_tool_name)
                assert not auth_tool.input_schema.get("properties")

                result = await session.call_tool(
                    "query_records_json", {"business_object": "Account", "business_component": "Account"}
                )
                assert not result.is_error
                text = result.content[0].text  # type: ignore[union-attr]
                assert "Record-X" in text
    data_calls = [r for r in upstream.siebel_requests if r[1] == "/data/Account/Account"]
    assert data_calls and data_calls[-1][2] == "user-a-sub"


async def test_streamable_foreign_principal_on_known_session_404(oauth2) -> None:
    """A session id is only usable with the credential that created it: B with
    A's Mcp-Session-Id answers 404, exactly as an unknown session."""
    hs = oauth2.hs
    token_a = _token(oauth2.key)
    async with _fresh_streamable(hs), _client(hs) as client:
        init = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert init.status_code == 200
        mcp_session_id = init.headers.get("mcp-session-id")
        assert mcp_session_id
        await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers={**{"Authorization": f"Bearer {token_a}"}, "mcp-session-id": mcp_session_id},
        )
        foreign = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "notifications/initialized"},
            headers={
                "Authorization": f"Bearer {_token(oauth2.key, 'user-b-sub')}",
                "mcp-session-id": mcp_session_id,
            },
        )
        assert foreign.status_code == 404


async def test_streamable_delete_evicts_session_state(oauth2) -> None:
    """DELETE ends the transport session and releases the per-user state
    (Siebel client, caches, session-scoped tokens); the id answers 404 after."""
    hs = oauth2.hs
    token = _token(oauth2.key)
    async with _fresh_streamable(hs), _client(hs) as client:
        headers = {"Authorization": f"Bearer {token}"}
        init = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, headers=headers
        )
        assert init.status_code == 200
        mcp_session_id = init.headers["mcp-session-id"]
        await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers={**headers, "mcp-session-id": mcp_session_id},
        )
        # One data call so the session holds a client + caches.
        data_call = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_records_json",
                    "arguments": {"business_object": "Account", "business_component": "Account"},
                },
            },
            headers={**headers, "mcp-session-id": mcp_session_id},
        )
        assert data_call.status_code == 200 and "Record-X" in data_call.text
        assert hs.sessions.count() >= 1
        assert any(key[3] == mcp_session_id for key in hs._streamable_sessions)
        delete = await client.delete("/mcp", headers={**headers, "mcp-session-id": mcp_session_id})
        assert delete.status_code in (200, 405)  # the SDK answers DELETE per spec
        # The per-user state was evicted with the session.
        assert not any(
            key[3] == mcp_session_id for key in hs._streamable_sessions
        ), "DELETE must drop the streamable session map entry"


