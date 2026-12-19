"""Verify an identity provider setup for mcp-siebel — section 5 of docs/keycloak-integration.md.

Runs the four checks of the guide against any IdP (the example Keycloak, or a
customer's), from a user's access token:

1. the user token: ``iss``, ``aud`` (the MCP URL **and** the server's own
   client K1), ``scope`` (the required scope), the Siebel login claim;
2. the token exchange as K1: ``aud`` is the Siebel target client K3, same
   ``sub``, the Siebel scopes, the login claim;
3. introspection of the exchanged token as K4: ``active: true``;
4. optionally, the MCP server: ``get_signed_in_user`` answers with the
   token's Siebel login.

Where the token comes from:

* ``--access-token`` / ``IDP_VERIFY_ACCESS_TOKEN`` — one captured through the
  harness or ``mcp-remote`` (the only way when the realm has MFA);
* ``--login USER`` — the script signs in itself with authorization code +
  PKCE through the IdP's HTML login form. That works on the example realm only.

Secrets come from the environment, never from arguments or files:
``MCP_SIEBEL_CLIENT_SECRET`` (K1), ``SIEBEL_INTROSPECT_SECRET`` (K4), and for
``--login`` the user's password in ``IDP_VERIFY_PASSWORD`` (or
``KC_SAMPLE_PASSWORD``). Tokens are never printed — only decoded claims that
the checks need.

    IDP_ISSUER=https://idp.example.com/realms/corp \\
    MCP_SIEBEL_CLIENT_SECRET=... SIEBEL_INTROSPECT_SECRET=... \\
    uv run python harness/eval/idp_verify.py --access-token "$TOKEN"

Exit code 0 only when every check that ran passed.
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

_REPO = Path(__file__).resolve().parents[2]
_PROTOCOL_VERSION = "2025-06-18"
_FAILED = False


def _claims(token: str) -> dict:
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def _as_list(value: object) -> list[str]:
    if isinstance(value, str):
        return value.split()
    return [str(item) for item in value or []]  # type: ignore[union-attr]


def _check(ok: bool, passed: str, failed: str, hint: str = "") -> bool:
    global _FAILED
    if ok:
        print(f"  ok    {passed}")
    else:
        _FAILED = True
        print(f"  FAIL  {failed}")
        if hint:
            print(f"        -> {hint}")
    return ok


def _login(client: httpx.Client, oidc: dict, args: argparse.Namespace) -> str:
    """Authorization code + PKCE S256 through the HTML login form (example realm)."""
    password = os.environ.get("IDP_VERIFY_PASSWORD") or os.environ.get("KC_SAMPLE_PASSWORD", "")
    if not password:
        sys.exit("--login needs the user's password in IDP_VERIFY_PASSWORD (or KC_SAMPLE_PASSWORD)")
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    page = client.get(
        oidc["authorization_endpoint"]
        + "?"
        + urllib.parse.urlencode(
            {
                "client_id": args.login_client,
                "redirect_uri": args.login_redirect_uri,
                "response_type": "code",
                "scope": "openid",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
        )
    )
    form = re.search(r'id="kc-form-login"[^>]*action="([^"]+)"', page.text)
    if page.status_code != 200 or not form:
        sys.exit(f"no login form from the IdP (status {page.status_code}) — use --access-token instead")
    done = client.post(html.unescape(form.group(1)), data={"username": args.login, "password": password})
    location = done.headers.get("location", "")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(location).query))
    if done.status_code != 302 or "code" not in query or query.get("state") != state:
        sys.exit("sign-in did not end in an authorization code (wrong password, or MFA/consent in the way)")
    token = client.post(
        oidc["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": query["code"],
            "redirect_uri": args.login_redirect_uri,
            "client_id": args.login_client,
            "code_verifier": verifier,
        },
    )
    if token.status_code != 200:
        sys.exit(f"code exchange failed: {token.status_code} {token.json().get('error', '')}")
    return token.json()["access_token"]


def _rpc(client: httpx.Client, url: str, headers: dict, payload: dict) -> httpx.Response:
    return client.post(url, headers=dict(headers), json=payload)


def _rpc_result(response: httpx.Response) -> dict:
    if "text/event-stream" in response.headers.get("content-type", ""):
        for line in response.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return {}
    return response.json()


def main() -> int:
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--issuer", default=env("IDP_ISSUER", ""), help="https://<host>/realms/<realm> (IDP_ISSUER)")
    parser.add_argument("--mcp-url", default=env("MCP_AUDIENCE", "https://mcp.localhost/mcp"))
    parser.add_argument("--required-scope", default=env("MCP_REQUIRED_SCOPE", "mcp:siebel"))
    parser.add_argument("--k1-client-id", default=env("IDP_MCP_CLIENT_ID", "mcp-siebel"))
    parser.add_argument("--k3-audience", default=env("IDP_SIEBEL_AUDIENCE", "siebel-rest"))
    parser.add_argument("--k4-client-id", default=env("IDP_INTROSPECT_CLIENT_ID", "siebel-introspect"))
    parser.add_argument("--login-claim", default=env("IDP_LOGIN_CLAIM", "siebel_user"))
    parser.add_argument("--role-claim", default=env("IDP_ROLE_CLAIM", "realm_access.roles"))
    parser.add_argument("--siebel-scopes", default="data service", help="space separated, expected in the exchanged token")
    # CA_BUNDLE_FILE in .env is relative to harness/deploy (compose's project directory).
    parser.add_argument("--ca", default=str(_REPO / "harness/deploy" / (env("CA_BUNDLE_FILE") or "certs/rootCA.pem")))
    parser.add_argument("--access-token", default=env("IDP_VERIFY_ACCESS_TOKEN", ""))
    parser.add_argument("--login", default="", help="sign in as this user (example realm only)")
    parser.add_argument("--login-client", default="mcp-desktop", help="public PKCE client for --login (K6)")
    parser.add_argument("--login-redirect-uri", default="http://127.0.0.1:8925/callback")
    parser.add_argument("--skip-mcp", action="store_true", help="do not call the MCP server (step 4)")
    args = parser.parse_args()
    if not args.issuer:
        parser.error("no issuer: pass --issuer or set IDP_ISSUER")
    if not (args.access_token or args.login):
        parser.error("no user token: pass --access-token (or IDP_VERIFY_ACCESS_TOKEN), or --login USER")
    k1_secret, k4_secret = env("MCP_SIEBEL_CLIENT_SECRET", ""), env("SIEBEL_INTROSPECT_SECRET", "")
    if not (k1_secret and k4_secret):
        parser.error("set MCP_SIEBEL_CLIENT_SECRET (K1) and SIEBEL_INTROSPECT_SECRET (K4) in the environment")

    if not Path(args.ca).is_file():
        parser.error(f"CA bundle not found: {args.ca} (pass --ca; use the system store with --ca /etc/ssl/cert.pem)")
    ctx = ssl.create_default_context(cafile=args.ca)
    client = httpx.Client(verify=ctx, timeout=30, follow_redirects=False)
    issuer = args.issuer.rstrip("/")

    print(f"IdP: {issuer}")
    oidc = client.get(issuer + "/.well-known/openid-configuration").json()
    _check(oidc.get("issuer") == issuer, "discovery: issuer matches", f"discovery says issuer {oidc.get('issuer')!r}")
    token = args.access_token or _login(client, oidc, args)

    # -- 1. the user token ------------------------------------------------------
    print("1. user token")
    user = _claims(token)
    audience = _as_list(user.get("aud"))
    _check(user.get("iss") == issuer, "iss equals the configured issuer", f"iss is {user.get('iss')!r}",
           "IDP_ISSUER / auth.oauth2.issuer must equal the token's iss exactly")
    _check(args.mcp_url in audience, f"aud contains the MCP URL {args.mcp_url}", f"aud {audience} lacks the MCP URL",
           "K2: add the 'Included Custom Audience' mapper and make the scope default on the signing-in client (K5/K6)")
    _check(args.k1_client_id in audience, f"aud contains K1 ({args.k1_client_id})", f"aud {audience} lacks {args.k1_client_id}",
           "K2: add the 'Included Client Audience' mapper for K1 — without it the token exchange is refused")
    _check(args.required_scope in _as_list(user.get("scope")), f"scope contains {args.required_scope}",
           f"scope is {user.get('scope')!r}", "K2 must be a default client scope of the signing-in client")
    login = user.get(args.login_claim)
    _check(bool(login), f"{args.login_claim} claim present ({login})", f"claim {args.login_claim!r} missing",
           "K7: user-attribute mapper on a default scope of the signing-in client; check the user has the attribute")
    node: object = user
    for part in args.role_claim.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    print(f"  info  role claim {args.role_claim}: {node}")

    # -- 2. token exchange as K1 -------------------------------------------------
    print("2. token exchange as K1")
    exchange = client.post(
        oidc["token_endpoint"],
        auth=(args.k1_client_id, k1_secret),
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "audience": args.k3_audience,
        },
    )
    if not _check(exchange.status_code == 200, "exchange accepted",
                  f"exchange refused: {exchange.status_code} {exchange.json().get('error', '')}",
                  "invalid_client: K1 secret / client authentication; access_denied: exchange switch on K1, or K1 missing from the token's aud"):
        return 1
    exchanged_token = exchange.json()["access_token"]
    swapped = _claims(exchanged_token)
    _check(args.k3_audience in _as_list(swapped.get("aud")), f"aud is {args.k3_audience}", f"aud is {swapped.get('aud')!r}",
           "K3: the exchange needs the audience scope on K1 (see 'Keycloak 26 findings' in the guide)")
    _check(swapped.get("sub") == user.get("sub"), "same sub as the user token", "sub differs",
           "the exchanged token must stay the same person")
    missing = [s for s in args.siebel_scopes.split() if s not in _as_list(swapped.get("scope"))]
    _check(not missing, f"scopes include {args.siebel_scopes}", f"scope {swapped.get('scope')!r} lacks {missing}",
           "K8: data/service as DEFAULT scopes on K1 (exchange) — and on the sign-in client, or the server refuses scope growth")
    _check(swapped.get(args.login_claim) == login and bool(login), f"{args.login_claim} survives the exchange",
           f"{args.login_claim} is {swapped.get(args.login_claim)!r} after the exchange", "K7 mapper must be a default scope on K1")

    # -- 3. introspection as K4 ----------------------------------------------------
    print("3. introspection as K4")
    introspection = client.post(oidc["introspection_endpoint"], auth=(args.k4_client_id, k4_secret),
                                data={"token": exchanged_token})
    body = introspection.json() if introspection.status_code == 200 else {}
    if introspection.status_code in (401, 403):
        hint = "K4 credentials wrong, or K4 is not a confidential client with its secret set"
    else:
        hint = ("Keycloak >= 26.6.2 reports a token as inactive unless the caller is in its audience — "
                "see 'The introspection switch' in the guide")
    _check(body.get("active") is True, "exchanged token is active at K4",
           f"introspection: status {introspection.status_code}, active={body.get('active')}", hint)

    # -- 4. the MCP server ------------------------------------------------------------
    if args.skip_mcp:
        print("4. MCP server: skipped")
    else:
        print("4. MCP server (get_signed_in_user)")
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": _PROTOCOL_VERSION, "Content-Type": "application/json"}
        init = _rpc(client, args.mcp_url, headers, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": _PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "idp-verify", "version": "0.1"}}})
        if _check(init.status_code == 200, "initialize accepted", f"initialize: {init.status_code}",
                  "401 invalid audience -> K2 / inbound.audience; see the troubleshooting table"):
            headers["MCP-Session-Id"] = init.headers["mcp-session-id"]
            _rpc(client, args.mcp_url, headers, {"jsonrpc": "2.0", "method": "notifications/initialized"})
            who = _rpc_result(_rpc(client, args.mcp_url, headers, {
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "get_signed_in_user", "arguments": {}}}))
            text = (who.get("result", {}).get("content") or [{}])[0].get("text", "{}")
            answered = json.loads(text).get("login") if text.startswith("{") else None
            _check(bool(login) and answered == login, f"the server acts as {answered}",
                   f"get_signed_in_user answered {text[:120]!r}, the token says {login!r}",
                   "Siebel 401: K8 scopes, K7 claim, or the K4 credentials at the Application Interface")

    print("\nIDP VERIFICATION " + ("FAILED" if _FAILED else "OK"))
    return 1 if _FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
