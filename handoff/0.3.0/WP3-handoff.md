# WP3 handoff — BFF authentication and session store

## State
- Branch / last commit: feat/0.3.0-harness @ tip = this handoff commit
- Commits of this WP:
  - `2d81bcc` feat(harness): WP3 — BFF authentication and session store
  - `chore(handoff): WP3 handoff` (this commit)
- Status: done

## What was built
- `harness/backend/src/mcp_siebel_harness/auth/`: `oidc.py` (discovery/JWKS lazily cached, Authlib code+refresh grants with PKCE S256, joserfc ID/access-token verification, server-side IdP logout), `service.py` (login state, callback checks, sessions, idle/absolute lifetimes, per-session refresh lock, logout), `router.py` (`/auth/login`, `/auth/callback`, `POST /auth/logout`, `current_session` dependency), `csrf.py` (`X-CSRF-Protection: 1` + Origin check).
- `store/` (SQLite, migrations via `PRAGMA user_version`, `login_states` + `sessions`), `crypto.py` (Fernet), `api/` (`/api/me`), `main.py` (`mcp-siebel-harness` entry point, fail-closed startup), `config.py` additions, `app.py` wiring + static UI mount + no-store headers.
- Stack: `deploy/Dockerfile.harness` (node build → python, non-root), `harness/.dockerignore`, compose service `harness` + volume `harness-data`, Traefik router `chat`, example config/`.env.example` updates.
- `harness/eval/bff_login_check.py`: scripted browser-equivalent sign-in/refresh/logout check (reused by WP8).
- Frontend: minimal session gate in `page.tsx` (+4 i18n keys).
- Tests: 48 new backend tests (72 total) with `tests/fake_idp.py` (local RSA keys, Keycloak-shaped endpoints).

## How to verify (must pass at the start of the next session)
- `git status --short` clean (ignore a stray `harness/backend/.pyproject.toml.swp` vim swap file if present — not mine, not committed); `git log --oneline -3` → this commit, `2d81bcc`, `b303193`.
- Stack down: `make down`; `uv run python -m pytest -q` → 765 passed; `make test` → backend 72 passed, ruff/mypy clean, frontend lint/i18n/typecheck/build green.
- `harness/deploy/.env` needs a **Fernet** `HARNESS_ENCRYPTION_KEY` (44 chars; generator one-liner in `.env.example`). The key in my local .env was replaced this session.
- Stack: `make up` (~1 min; if the realm file changed since the DB volume was created: `make down && docker volume rm mcp-siebel-harness_keycloak-db`). Then, from `harness/backend` with `.env` exported:
  `uv run python ../eval/bff_login_check.py --user cable --expect-roles siebel-reader` → "BFF LOGIN FLOW OK";
  `uv run python ../eval/external_mcp_client.py --user cable` (also ccheng, mnash) → "EXTERNAL MCP CLIENT FLOW OK".
- Real refresh: lower the realm's `accessTokenLifespan` to 90 (kcadm), run the check with `--wait-refresh 45`, expect `access token refreshed` in `docker logs mcp-siebel-harness-harness-1`; restore 300 afterwards. (Currently 300; a fresh import also gives the default.)

## Deviations from PLAN.md
- Minimal UI session gate and static mount pulled into WP3 — recorded (yes).
- Realm: `profile` scope, trailing-slash post-logout URI — recorded (yes).
- Traefik `no-buffer` middleware removed — recorded (yes).
- Logout without `id_token_hint` — recorded (yes).

## Known issues and open points
- The UI gate was **not verified in a real browser** (the Playwright browser does not trust the mkcert CA, and I did not bypass validation). The script covers the backend; a human should open https://chat.localhost once (or WP5's Playwright with the CA trusted).
- Per-process state: the refresh lock and JWKS cache assume one uvicorn worker (the container runs one). Document in WP9.
- SQLite is accessed synchronously from async handlers (sub-ms, PoC); revisit in WP4 if the agent loop makes it matter.
- Token streaming through Traefik (SSE) is unverified until WP4 adds an SSE endpoint — check it then.
- `depends_on: keycloak` on profile-less services (mcp-siebel, siebel-mock, now harness) still needs restructuring for `customer-idp` (WP7). K4 introspection switch note from WP2b still owed to the WP7 guide.
- Open items O1–O7 unchanged.

## Environment notes
- Harness container: port 8300 internal, config `/config/harness.config.json` (the example file mounted), data volume `harness-data` at `/data`, `SSL_CERT_FILE=/certs/rootCA.pem`, secrets from `.env` (`HARNESS_CLIENT_SECRET` → `HARNESS_OAUTH_CLIENT_SECRET`, `HARNESS_ENCRYPTION_KEY`).
- `llm.base_url` in the example config points at `llm-mock`, which does not exist until WP4 (not contacted yet).

## Next work package
- WP4 — MCP client, LLM providers, agent loop, streaming API, conversation storage (PLAN.md 8.4, 13; suggested split WP4a MCP client + providers, WP4b agent loop + streaming API + storage). Decide the split at the start and record it.
- Inputs it relies on from this WP: `current_session` dependency and `SessionContext.access_token` (in-memory, refreshed) for the MCP Bearer header; `Store`/migrations (append new migrations for conversations/messages); `app.state.settings`; CSRF dependency for unsafe `/api` calls (`require_csrf`, apply at the `/api` router); `bff_login_check.py` pattern for signing in from scripts; compose `harness` service; `tests/fake_idp.py` + `conftest.sign_in`.
- First steps: 1) verify as above; 2) add `mcp_client.py` (official MCP SDK, Streamable HTTP, `Authorization: Bearer` per request from the live session, CA via `SSL_CERT_FILE`); 3) provider protocol + OpenAI-compat and Anthropic adapters tested with recorded responses; 4) llm-mock service (OpenAI-compatible, scripted tool calls) in compose + `test` profile; 5) agent loop, SSE API, conversation storage; chat turn with a tool call as `cable` against the stack.
- Watch out for: tokens must stay out of logs/audit (the leak test in `test_auth_session.py` is the model — extend it to the agent path); the harness must never import `mcp_siebel` (the MCP SDK `mcp` is fine); do not attach Traefik's buffering middleware; the harness image needs `mcp`/provider deps added to `pyproject.toml`; Keycloak access token lifespan is 300 s and the BFF refreshes within 60 s of expiry — long tool loops must fetch the token per call, not once per turn.
