# WP2a handoff — Traefik, certificates, Keycloak + Postgres + setup, example realm

## State

- Branch / last commit: `feat/0.3.0-harness`, tip = this handoff commit
- Commits of this WP:
  - `89adcd3` feat(harness): container stack WP2a — Traefik, certificates, compose skeleton
  - `311e9ee` feat(harness): example Keycloak realm, setup script, customer partial import
  - `chore(handoff): WP2a handoff` (this commit)
- Status: split (WP2a done — WP2 is WP2a + WP2b; remaining part: WP2b)

## What was built

- `harness/deploy/compose.yaml`: traefik (`v3.8.3`), keycloak
  (`quay.io/keycloak/keycloak:26.8.3`, both exact tags), keycloak-db
  (`postgres:18.7`), keycloak-setup (one-shot, same keycloak image), all
  three keycloak services under the `example-idp` profile. One internal
  network; Traefik carries the public hostnames as aliases so
  `https://auth.localhost` is the same issuer URL inside and outside the
  stack, with the same certificate. Healthchecks work without curl
  (bash `/dev/tcp` for Keycloak, `--ping` entrypoint for Traefik).
- Traefik config (static + dynamic): HTTP→HTTPS redirect, inert letsencrypt
  resolver (email via compose command line), local TLS from the mkcert
  certificate, middlewares (strip client-supplied identity headers;
  security headers; no buffering), the `auth` router. The `chat` and `mcp`
  routers are **deliberately absent** — they come with their services in
  WP2b.
- `certs/scripts/certs.sh` + `make certs`: mkcert certificate with **explicit
  SANs** (chat/auth/mcp/siebel.localhost, localhost, 127.0.0.1) plus
  rootCA.pem for the containers. A failed `mkcert -install` (no TTY for
  sudo) is a warning — only browser trust needs it.
- `harness/deploy/.env.example`: every key the stack reads (bootstrap admin,
  db, sample password, five client secrets, ACME email, harness/LLM keys,
  real-siebel placeholders).
- `keycloak/realm-example.json`: objects K1–K9 with the example IDs, the
  test-only `eval-direct` client, users cable/ccheng/mnash with
  `siebel_user` attributes and realm roles; the `roles` client scope is
  defined explicitly (imported realms get no standard scopes — without it
  no `realm_access` claim is minted). The K1 token-exchange switch is the
  KC 26.2+ client attribute `standard.token.exchange.enabled`.
- `keycloak/setup-realm.sh` (keycloak-setup): sets the five client secrets
  and three user passwords from `.env` via kcadm.
- `keycloak/customer-partial-import.example.json`: generated from the realm
  (`harness/backend/dev/generate_partial_import.py`) minus users/eval-direct,
  `<domain>` placeholders; `tests/test_keycloak_files.py` keeps both files
  in sync and pins the K1–K9 structure and secret-freeness.
- Makefile `certs`/`up`/`down` are real; `harness/README.md` quick start.

## How to verify (must pass at the start of the next session)

- `cd "/Users/uritter/Development/PaW Development/mcp-siebel" && git status --short` → clean, on `feat/0.3.0-harness`
- `git log --oneline -3` → the WP2a handoff commit, `311e9ee`, `89adcd3`
- `uv run python -m pytest -q` → 765 passed
- `cd harness/backend && uv run python -m pytest -q` → 24 passed (incl. the keycloak-file tests)
- Stack (Docker Desktop must be running): `cp harness/deploy/.env.example harness/deploy/.env` if `harness/deploy/.env` is missing, then `make up`, wait ~45 s, then as a token sanity check sign in via https://auth.localhost/realms/siebel-example/protocol/openid-connect/token with `eval-direct` + `cable` (password grant, secret from `.env`), decode the access token: `aud` contains `https://mcp.localhost/mcp` and `mcp-siebel`, `siebel_user` is `CABLE`, `realm_access.roles` is `["siebel-reader"]`. Then `make down` (leave nothing running).

## Deviations from PLAN.md

None in substance; planner-level details recorded in DECISIONS.md: explicit
SANs instead of a wildcard (OpenSSL 3 refuses `*.localhost` matches — would
have broken the Python BFF), the `example-idp` profile name, exact tags
26.8.3 / v3.8.3 / 18.7, realm roles instead of client roles for K9, the
`roles` scope defined by hand, kcadm workarounds in setup-realm.sh.

## Known issues and open points

- `users/{id}/reset-password` 404s on Keycloak 26.8.3 although the docs list
  it ([UserResource.java](https://github.com/keycloak/keycloak/blob/main/services/src/main/java/org/keycloak/services/resources/admin/UserResource.java));
  the setup script uses `PUT users/{id}` with an embedded `credentials`
  array instead. If a later Keycloak fixes the endpoint, either path works.
- The token-exchange scope behaviour (O2) is unverified until WP2b: the
  exchanged token's `aud`/`scope` will be checked there against the mock.
- `mkcert -install` has not run (no TTY): browsers show a warning for
  *.localhost until the maintainer runs it once in a real terminal.
- `.env` exists locally with random values (never committed); the sample
  user password is in it — fine for a local example, never for anything else.
- Open items O1–O7 (PLAN.md section 16) otherwise unchanged.

## Environment notes

- Docker Desktop 29.9.3 daemon; compose v5.7.1; mkcert 1.4.4 (installed this
  session via brew). Docker Desktop was started via `open -a Docker`.
- Local hostnames: `auth.localhost` (example Keycloak), later `chat`,
  `mcp`, `siebel`. Certificates and CA: `harness/deploy/certs/` (git-ignored).
- The stack was `make down`-ed at session end; volumes kept (realm data
  survives unless `docker volume rm mcp-siebel-harness_keycloak-db`).

## Next work package

- WP2b (PLAN.md section 13, WP2 split recorded in STATUS.md): mcp-siebel
  image and config in the stack, Siebel mock moved from
  `dev/edge-sandbox/siebel_mock.py` and extended (Keycloak introspection via
  K4, per-user data for CABLE/CCHENG/MNASH, `SBL_USER`-only and token-less
  requests rejected), llm-mock, the `chat`/`mcp` Traefik routers
  (`/mcp` + `/.well-known/oauth-protected-resource*` only), the
  real-siebel/test profiles, removal of `dev/edge-sandbox/` and reference
  updates (CLAUDE.md, CHANGELOG.md, docs/mcp-clients.md,
  docs/deployment-edge.md).
- Inputs it relies on from this WP: the compose skeleton and `example-idp`
  profile (add services with no profile for mcp-siebel/harness; `test`
  profile adds llm-mock), the traefik dynamic config (routers.yml to
  extend), `certs/rootCA.pem` as `SIEBEL_CA_BUNDLE` for mcp-siebel,
  `.env.example` keys, the realm objects K1–K4 the mock needs (introspect
  with `siebel-introspect`, audience `siebel-rest`).
- First steps:
  1. Verify per the commands above; read PLAN.md sections 9, 10 and the
     `dev/edge-sandbox/` sources (siebel_mock.py, siebel-mock.Dockerfile,
     Dockerfile, nginx-placeholder.conf for what to keep).
  2. Write the mcp-siebel image (Dockerfile from `dev/edge-sandbox/Dockerfile`
     as the starting point) + a generated config file (oauth2 mode,
     `environment: dev` locally, `downstream.strategy: token_exchange`,
     audience `siebel-rest`, issuer `https://auth.localhost/realms/siebel-example`,
     inbound audience `https://mcp.localhost/mcp`).
  3. Port and extend the mock: introspect every bearer token at
     `https://auth.localhost` with K4; per-user data from
     `tests/fixtures/siebel_26x/` shapes.
  4. Traefik: add the `mcp` router (only the two path families) and the
     internal-only mock routing; compose services + profiles.
  5. Done-when check: `make up` serves `auth`, `mcp` (401 + metadata) and
     the mock; a scripted PKCE client (K6 `mcp-desktop`) completes a tool
     call as `cable` — then remove `dev/edge-sandbox/` and update the
     references.
- Watch out for:
  - mcp-siebel's own Dockerfile must stay in `harness/deploy/mcp-siebel/`
    (PLAN.md section 10 allows exactly this server change).
  - The mock needs the root CA mounted to call `https://auth.localhost`
    (set `SSL_CERT_FILE`), and K4's secret from `.env`.
  - The external-client scripted PKCE flow needs `mcp-desktop`'s redirect
    `http://127.0.0.1:8925/callback` (already in the realm).
  - `down -v` semantics: `make down` keeps volumes; document a `clean`
    target only if WP2b needs it.
