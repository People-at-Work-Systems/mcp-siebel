"""An external MCP client against the local harness stack — scripted, no browser.

Implements exactly what a real external MCP client (Claude Desktop /
``mcp-remote``, ChatGPT connector) does, per the 0.3.0 plan:

1. discovery: 401 + ``WWW-Authenticate: Bearer resource_metadata=…`` on
   ``/mcp``, RFC 9728 metadata, OIDC discovery;
2. authorization code + PKCE S256 as the public client ``mcp-desktop`` (K6),
   signing in through the example Keycloak login form (test realm only —
   this script exists because the realm allows exactly that; a customer
   realm would have MFA the script cannot answer);
3. MCP over Streamable HTTP: ``initialize``, ``tools/list``, and tool calls
   as the signed-in person.

Run from the repository root with the stack up (``make up``):

    KC_SAMPLE_PASSWORD=... uv run python harness/eval/external_mcp_client.py --user cable

Exits non-zero when any step of the flow fails. The WP8 E2E workflow reuses
this client; it is a test aid, never part of the harness backend.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import secrets
import ssl
import sys
import urllib.parse
from pathlib import Path

import httpx

_REPO = Path(__file__).resolve().parents[2]  # the repository root
_DEFAULT_CA = _REPO / "harness" / "deploy" / "certs" / "rootCA.pem"
_MCP_URL = "https://mcp.localhost/mcp"
_ISSUER = "https://auth.localhost/realms/siebel-example"
_CLIENT_ID = "mcp-desktop"
_REDIRECT_URI = "http://127.0.0.1:8925/callback"
_PROTOCOL_VERSION = "2025-06-18"


def _ca_bundle(ca: str) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=ca)


def _parse_sse_or_json(response: httpx.Response) -> dict:
    """Streamable HTTP answers with either one JSON object or an SSE stream
    of ``data:`` lines — both carry one JSON-RPC message per response here."""
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        for line in response.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[len("data:"):].strip())
        raise RuntimeError("empty SSE response")
    return response.json()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="cable")
    parser.add_argument("--password", default=os.environ.get("KC_SAMPLE_PASSWORD", ""))
    parser.add_argument("--ca", default=str(_DEFAULT_CA))
    parser.add_argument("--client-id", default=_CLIENT_ID)
    parser.add_argument("--redirect-uri", default=_REDIRECT_URI)
    parser.add_argument("--mcp-url", default=_MCP_URL)
    parser.add_argument("--issuer", default=_ISSUER)
    parser.add_argument("--query-tool", default="query_data", help="tool to call for the data round-trip")
    args = parser.parse_args()
    if not args.password:
        parser.error("no password: pass --password or set KC_SAMPLE_PASSWORD")

    ctx = _ca_bundle(args.ca)
    client = httpx.Client(verify=ctx, timeout=30, follow_redirects=False)

    # -- 1. discovery ----------------------------------------------------------
    response = client.post(args.mcp_url, json={"jsonrpc": "2.0", "id": 0, "method": "ping"})
    if response.status_code != 401:
        print(f"FAIL: expected 401 without a token, got {response.status_code}")
        return 1
    authenticate = response.headers.get("www-authenticate", "")
    print(f"401 challenge: {authenticate[:80]}…")
    if "resource_metadata" not in authenticate:
        print("FAIL: no resource_metadata in the WWW-Authenticate challenge")
        return 1

    well_known = urllib.parse.urljoin(args.mcp_url, "/.well-known/oauth-protected-resource/mcp")
    metadata = client.get(well_known).json()
    authorization_servers = metadata.get("authorization_servers") or []
    print(f"protected resource: {metadata.get('resource')}  servers: {authorization_servers}")
    if not authorization_servers:
        print("FAIL: no authorization_servers in the protected-resource metadata")
        return 1

    oidc = client.get(args.issuer.rstrip("/") + "/.well-known/openid-configuration").json()
    authorize_url, token_endpoint = oidc["authorization_endpoint"], oidc["token_endpoint"]
    print(f"issuer: {args.issuer}")

    # -- 2. authorization code + PKCE S256 ------------------------------------
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    authorize_request = authorize_url + "?" + urllib.parse.urlencode(
        {
            "client_id": args.client_id,
            "redirect_uri": args.redirect_uri,
            "response_type": "code",
            "scope": "openid",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    login = client.get(authorize_request)
    if login.status_code != 200 or "kc-form-login" not in login.text:
        print(f"FAIL: no login form (status {login.status_code})")
        return 1
    action = html.unescape(re.search(r'id="kc-form-login"[^>]*action="([^"]+)"', login.text).group(1))
    auth_response = client.post(
        action,
        data={"username": args.user, "password": args.password},
    )
    location = auth_response.headers.get("location", "")
    if auth_response.status_code != 302 or "code=" not in location:
        print(f"FAIL: sign-in did not redirect with a code (status {auth_response.status_code})")
        return 1
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(location).query))
    if query.get("state") != state:
        print("FAIL: state mismatch")
        return 1
    print(f"sign-in ok as {args.user}, code obtained")

    token_response = client.post(
        token_endpoint,
        data={
            "grant_type": "authorization_code",
            "code": query["code"],
            "redirect_uri": args.redirect_uri,
            "client_id": args.client_id,
            "code_verifier": verifier,
        },
    )
    if token_response.status_code != 200:
        print(f"FAIL: token exchange failed: {token_response.status_code} {token_response.text[:200]}")
        return 1
    access_token = token_response.json()["access_token"]
    claims = json.loads(base64.urlsafe_b64decode(access_token.split(".")[1] + "=="))
    print(f"token ok: sub={claims.get('sub', '')[:8]}… aud={claims.get('aud')} siebel_user={claims.get('siebel_user')}")

    # -- 3. MCP over Streamable HTTP ------------------------------------------
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": _PROTOCOL_VERSION,
        "Content-Type": "application/json",
    }

    def rpc(payload: dict) -> httpx.Response:
        return client.post(args.mcp_url, headers=dict(headers), json=payload)

    init = rpc(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "harness-external-client-check", "version": "0.1"},
            },
        }
    )
    if init.status_code != 200:
        print(f"FAIL: initialize failed: {init.status_code} {init.text[:200]}")
        return 1
    headers["MCP-Session-Id"] = init.headers["mcp-session-id"]
    rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
    server = _parse_sse_or_json(init).get("result", {}).get("serverInfo", {})
    print(f"initialize ok: {server.get('name')} {server.get('version')}")

    tools = _parse_sse_or_json(
        rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    ).get("result", {}).get("tools", [])
    tool_names = [tool["name"] for tool in tools]
    print(f"tools/list ok: {len(tool_names)} tools")
    if "get_signed_in_user" not in tool_names or args.query_tool not in tool_names:
        print(f"FAIL: expected tools missing from: {tool_names}")
        return 1

    who = _parse_sse_or_json(
        rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "get_signed_in_user", "arguments": {}}})
    )
    who_text = who.get("result", {}).get("content", [{}])[0].get("text", "")
    who_json = json.loads(who_text)
    print(f"get_signed_in_user: {who_json}")
    if who_json.get("login") != claims.get("siebel_user"):
        print("FAIL: the server does not act as the signed-in person")
        return 1

    data = _parse_sse_or_json(
        rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": args.query_tool, "arguments": {"business_object": "Account"}}})
    )
    data_text = data.get("result", {}).get("content", [{}])[0].get("text", "")
    print(f"{args.query_tool} (Account): {data_text[:200]}…")
    if claims.get("siebel_user", "").upper() not in data_text.upper():
        print("FAIL: the query result does not show this user's data")
        return 1

    print("\nEXTERNAL MCP CLIENT FLOW OK — discovery, PKCE sign-in, token, tool calls as the person.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
