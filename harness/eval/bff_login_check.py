"""The harness's sign-in, scripted like a browser — no browser needed.

Walks the BFF flow of PLAN.md section 6.2 against the running local stack
(``make up``), following the real redirects through the example Keycloak and
posting its login form (test realm only: a customer realm has MFA this script
cannot answer):

1. ``/api/me`` without a session → 401;
2. ``/auth/login`` → redirect to Keycloak with PKCE S256, state, nonce; the
   login cookie flags;
3. the Keycloak login form, then the callback → session cookie (HttpOnly,
   Secure, SameSite=Lax, ``__Host-``), redirect to the UI;
4. ``/api/me`` → the signed-in person and roles, and no token anywhere in the
   response;
5. optionally (``--wait-refresh SECONDS``) wait past the access token's
   lifetime and check the session still works — the BFF refreshed it;
6. logout → the IdP's end-session page returns to the harness, the session and
   the Keycloak SSO session are gone, a stale cookie is refused.

Run from the repository root with the stack up:

    KC_SAMPLE_PASSWORD=... uv run python harness/eval/bff_login_check.py --user cable

Exits non-zero when any check fails. The WP8 E2E reuses it; it is a test aid,
never part of the harness backend.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import ssl
import sys
import time
import urllib.parse
from pathlib import Path

import httpx

_DEFAULT_CA = Path(__file__).resolve().parents[1] / "deploy" / "certs" / "rootCA.pem"
_COOKIE = "__Host-harness_session"
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.")

_failures: list[str] = []


def check(ok: bool, message: str) -> None:
    print(("ok   " if ok else "FAIL ") + message)
    if not ok:
        _failures.append(message)


def _keycloak_login(client: httpx.Client, form_page: httpx.Response, user: str, password: str) -> httpx.Response:
    match = re.search(r'id="kc-form-login"[^>]*action="([^"]+)"', form_page.text)
    if form_page.status_code != 200 or not match:
        raise SystemExit(f"FAIL: no Keycloak login form (status {form_page.status_code})")
    return client.post(html.unescape(match.group(1)), data={"username": user, "password": password})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="cable")
    parser.add_argument("--password", default=os.environ.get("KC_SAMPLE_PASSWORD", ""))
    parser.add_argument("--base", default="https://chat.localhost")
    parser.add_argument("--ca", default=str(_DEFAULT_CA))
    parser.add_argument("--expect-roles", default="", help="comma-separated roles /api/me must report")
    parser.add_argument("--wait-refresh", type=int, default=0, help="seconds to wait, then check the session survives")
    args = parser.parse_args()
    if not args.password:
        parser.error("no password: pass --password or set KC_SAMPLE_PASSWORD")

    client = httpx.Client(
        verify=ssl.create_default_context(cafile=args.ca), timeout=30, follow_redirects=False, base_url=args.base
    )
    csrf = {"X-CSRF-Protection": "1", "Origin": args.base}

    # 1 -- no session
    check(client.get("/api/me").status_code == 401, "no session: /api/me is 401")

    # 2 -- login redirect
    login = client.get("/auth/login")
    location = login.headers.get("location", "")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(location).query))
    check(login.status_code == 302 and "/protocol/openid-connect/auth" in location, "login redirects to Keycloak")
    check(
        query.get("code_challenge_method") == "S256" and bool(query.get("state")) and bool(query.get("nonce")),
        "authorization request carries PKCE S256, state and nonce",
    )
    login_cookie = next((c for c in login.headers.get_list("set-cookie") if c.startswith("__Host-harness_login=")), "")
    check(
        all(flag in login_cookie.lower() for flag in ("httponly", "secure", "samesite=lax")),
        "login cookie is HttpOnly, Secure, SameSite=Lax",
    )

    # 3 -- Keycloak form, callback
    form = client.get(location)
    sign_in = _keycloak_login(client, form, args.user, args.password)
    callback = sign_in.headers.get("location", "")
    check(sign_in.status_code == 302 and callback.startswith(args.base + "/auth/callback?"), "Keycloak redirects back")
    done = client.get(callback)
    session_cookie = next((c for c in done.headers.get_list("set-cookie") if c.startswith(_COOKIE + "=")), "")
    check(done.status_code == 302 and done.headers.get("location") == "/", "callback redirects to the UI")
    check(
        all(flag in session_cookie.lower() for flag in ("httponly", "secure", "samesite=lax", "path=/")),
        "session cookie is HttpOnly, Secure, SameSite=Lax, Path=/",
    )
    check("domain" not in session_cookie.lower(), "session cookie has no Domain attribute (__Host-)")

    # 4 -- who am I
    me = client.get("/api/me")
    check(me.status_code == 200, "/api/me is 200 with a session")
    body = me.json() if me.status_code == 200 else {}
    print(f"     me = {body}")
    check(body.get("username") == args.user, f"signed in as {args.user}")
    check(body.get("siebel_login") == args.user.upper(), "Siebel login comes from the token claim")
    if args.expect_roles:
        expected = {r for r in args.expect_roles.split(",") if r}
        check(expected <= set(body.get("roles", [])), f"roles include {sorted(expected)}")
    check(not _JWT.search(me.text + str(me.headers)), "no token in the /api/me response")
    ui = client.get("/")
    check(ui.status_code == 200 and "<html" in ui.text.lower(), "the static UI is served at /")

    # 5 -- refresh
    if args.wait_refresh:
        print(f"     waiting {args.wait_refresh}s for the access token to need a refresh …")
        time.sleep(args.wait_refresh)
        again = client.get("/api/me")
        check(again.status_code == 200, "session survives the access token's lifetime (refreshed behind it)")

    # 6 -- logout
    stale = client.cookies.get(_COOKIE)
    check(client.post("/auth/logout").status_code == 403, "logout without the CSRF header is refused")
    out = client.post("/auth/logout", headers=csrf)
    check(out.status_code == 200 and "redirect_to" in out.json(), "logout answers with the IdP logout URL")
    target = out.json().get("redirect_to", "")
    check("id_token_hint" not in target, "no ID token in the logout URL")
    landing = client.get(target)
    # Keycloak either redirects straight back (session already ended) or shows
    # a confirmation page; the first is what we expect without id_token_hint
    # because the BFF ended the SSO session server-side.
    check(
        landing.status_code in (302, 303) and landing.headers.get("location", "").rstrip("/") == args.base,
        f"Keycloak's end-session returns to the harness without a confirmation page (got {landing.status_code})",
    )
    check(client.get("/api/me").status_code == 401, "after logout: /api/me is 401")
    if stale:
        client.cookies.set(_COOKIE, stale, domain=urllib.parse.urlparse(args.base).hostname)
        check(client.get("/api/me").status_code == 401, "a stale session cookie is refused")
    again = client.get(client.get("/auth/login").headers["location"])
    check(again.status_code == 200 and "kc-form-login" in again.text, "the Keycloak SSO session is gone (login form again)")

    print("\nBFF LOGIN FLOW " + ("FAILED: " + "; ".join(_failures) if _failures else "OK"))
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
