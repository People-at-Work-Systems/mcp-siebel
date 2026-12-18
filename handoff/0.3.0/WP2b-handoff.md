# WP2b handoff — mcp-siebel and the Siebel mock in the stack; edge-sandbox removed

## State

- Branch / last commit: `feat/0.3.0-harness`, tip = this handoff commit
- Commits of this WP:
  - `d7ca133` feat(harness): WP2b — mcp-siebel and the Siebel mock in the stack; dev/edge-sandbox removed
  - `chore(handoff): WP2b handoff` (this commit)
- Status: done (with WP2a, all of WP2 is done)

## What was built

- mcp-siebel in the stack: `harness/deploy/mcp-siebel/Dockerfile` (builds the
  package with `[http]` from the repo root — the one server-side change
  PLAN.md section 10 allows) and `config.json` (oauth2, `environment: dev`,
  issuer `https://auth.localhost/realms/siebel-example`, inbound audience
  `https://mcp.localhost/mcp`, required scope `mcp:siebel`,
  `token_exchange` → `siebel-rest`, login claim `siebel_user`, mkcert root
  CA as `ca_bundle`). Traefik routes only `/mcp` and
  `/.well-known/oauth-protected-resource*`; the internal `:8444` entrypoint
  carries the mock (`siebel.localhost:8444`, not published to the host).
- The Siebel mock (`harness/deploy/siebel-mock/`), ported from
  `dev/edge-sandbox/siebel_mock.py` and extended: introspection of every
  bearer token at Keycloak with `siebel-introspect` (K4); token-less and
  `SBL_USER`-only requests → 401; per-user data (CABLE 12 / CCHENG 3 /
  MNASH 7 accounts, different responsibilities and employees); the
  response shapes of `tests/fixtures/siebel_26x` (searchspec/sortspec/paging,
  `total-record-count`, `Link` nextSet, describe catalogue + component,
  child records, the 26.x repository field API, `EAILOVService`); logging of
  login + audience per introspected call.
- `harness/eval/external_mcp_client.py`: scripted external MCP client —
  401/metadata discovery, authorization code + PKCE S256 as `mcp-desktop`
  (K6) through the Keycloak login form, MCP over Streamable HTTP
  (initialize/tools/list/tools/call). Reused by the WP8 E2E.
- `dev/edge-sandbox/` removed; references updated in `CLAUDE.md` (layout),
  `docs/deployment-edge.md`, `docs/mcp-clients.md`, `harness/README.md`.

## How to verify (must pass at the start of the next session)

- `cd "/Users/uritter/Development/PaW Development/mcp-siebel" && git status --short` → clean, on `feat/0.3.0-harness`
- `git log --oneline -3` → this commit, `d7ca133`, `e4dc091`
- `uv run python -m pytest -q` → 765 passed — **run with the stack down** (`make down` first): one test failed transiently while the stack was up (port/network interference), green in two runs with it down
- `cd harness/backend && uv run python -m pytest -q` → 24 passed
- Full stack flow (Docker Desktop running): `make up`, wait ~60 s, then:
  `cd harness/deploy && KC_SAMPLE_PASSWORD=<from .env> uv run --project ../backend python ../eval/external_mcp_client.py --user cable`
  → ends with "EXTERNAL MCP CLIENT FLOW OK", `get_signed_in_user` → CABLE,
  `query_data` → 12 accounts; `--user ccheng` → 3, `--user mnash` → 7. Then
  `make down`.
- Expected: `docker logs mcp-siebel-harness-siebel-mock-1` shows
  `introspection ok: login=<LOGIN> aud=siebel-rest` for every mock call.

## Deviations from PLAN.md

None in substance. Key findings that shaped the realm (all recorded in
DECISIONS.md): Keycloak 26 mints `sub` only via the `basic` client scope; the
server's no-scope-growth check requires the Siebel scopes on the sign-in
clients too; standard token exchange v2 mints the audience from the
requester's default scopes (K1 needed a dedicated audience scope); Keycloak
≥ 26.6.2 introspects only for clients in the token's audience (K4 needed the
deprecated compatibility switch — **this affects real customer deployments**;
WP7 must document it in `docs/keycloak-integration.md`). The 0.2.3 CHANGELOG
entry mentioning `dev/edge-sandbox` stays untouched — it describes that
release.

## Known issues and open points

- **K4 introspection switch** (`allow.token.introspection.without.audience.check`,
  deprecated in KC): a real Siebel deployment on Keycloak ≥ 26.6.2 hits the
  same wall. WP7 must add this to the guide's troubleshooting and security
  notes (with the alternative: make the introspection client an audience of
  the Siebel token, which needs host-app-side changes).
- O2 (token-exchange scope behaviour per Keycloak version) — the
  verification steps are now concretely known and exercised; fold them into
  the guide in WP7.
- The harness container and `chat` Traefik router are **not** in the stack
  yet (WP3 adds them — its done-when needs login/logout in the stack).
- `depends_on: keycloak` on the profile-less mcp-siebel/siebel-mock will need
  restructuring for the `customer-idp` profile (WP7).
- A security-review plugin flagged the mock's unverified JWT decode: it is
  deliberate and safe — the decode runs only after Keycloak's
  server-side introspection confirmed the token; the introspection result is
  the security decision, the decode only reads identity fields (documented
  in the mock's docstring).
- Open items O1–O7 otherwise unchanged.

## Environment notes

- Same as WP2a (Docker Desktop 29.9.3, mkcert 1.4.4, `harness/deploy/.env`
  with local random values, certificates in `harness/deploy/certs/`).
- The stack was `make down`-ed; the realm volume survives (a fresh import
  needs `docker volume rm mcp-siebel-harness_keycloak-db` — the realm file
  changed in this WP, so a re-import happened during the session; the current
  volume already carries the final realm).

## Next work package

- WP3 — BFF authentication and session store (PLAN.md sections 8.3, 13):
  OIDC login/callback/refresh/logout with Authlib, server-side sessions in
  SQLite (encrypted tokens), HttpOnly/Secure/SameSite=Lax cookie, CSRF,
  roles from the access token. Done when: login/logout/refresh work in the
  stack (which needs the harness container + `chat` router added to compose).
- Inputs it relies on from this WP: the Keycloak client `harness` (K5,
  redirect `https://chat.localhost/auth/callback`, PKCE S256, default scopes
  `basic roles mcp:siebel siebel-user data service`), its secret from
  `.env` (`HARNESS_CLIENT_SECRET`), the issuer
  `https://auth.localhost/realms/siebel-example`, the harness backend
  config model (WP1) with `oidc` / `storage` sections, the mkcert CA
  (`SSL_CERT_FILE`) for the BFF's calls to `auth.localhost`, the compose
  skeleton (no profile for the harness service), Traefik `routers.yml` for
  the `chat` router, `harness.config.example.json` already pointing at
  the local stack.
- First steps:
  1. Verify per the commands above (stack down for the suites).
  2. Read PLAN.md section 8.3 and `docs/configuration.md`'s auth section
     for the server-side contrast; decide the harness session store schema
     (sessions, tokens; conversations/messages/audit come in WP4/WP6 —
     keep the store module ready to grow).
  3. `harness/backend/src/mcp_siebel_harness/auth/` with Authlib: login
     (authorization code + PKCE S256, `state`/`nonce` server-side), callback
     (state check, code exchange, ID token validation), refresh
     (serialised per session), logout (local + RP-initiated); roles from
     the configurable claim path.
  4. SQLite store with `cryptography` Fernet token encryption; CSRF (custom
     header + same-origin); `/api/me`.
  5. Compose: harness service (build the backend, uvicorn, `chat` router)
     so login works end-to-end at https://chat.localhost; tests green;
     handoff.
- Watch out for:
  - Tokens never in the browser (HttpOnly cookie only), never in logs —
    tests check with synthetic markers (PLAN.md 12.1).
  - The BFF runs inside the network: `auth.localhost` resolves to Traefik
    with the mkcert cert — mount `rootCA.pem` and set `SSL_CERT_FILE`
    (the mock already shows the pattern).
  - Authlib's OIDC client fetches `.well-known/openid-configuration` from
    the issuer at startup or lazily — plan the failure mode when the IdP
    is briefly unreachable.
  - Keycloak requires the harness client's secret via a secure env var;
    `HARNESS_CLIENT_SECRET` is already in `.env`.
