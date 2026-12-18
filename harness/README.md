# mcp-siebel harness

A lightweight **reference implementation** of how a host application signs
people in and talks to [mcp-siebel](../README.md) as that person: a browser
chat behind an OIDC provider (Keycloak by default), a FastAPI
backend-for-frontend that holds the tokens, and extended guardrails on top of
the server's own. It is PoC-grade example code — meant to be read and
understood, not a product.

The harness replaces the pattern of the `authenticate` tool removed in
mcp-siebel 0.2.3: signing in is the host's job, never a tool call.

Status: **under construction (release 0.3.0)**. Done so far: the backend and
frontend skeletons (WP1), the container stack with Traefik, Keycloak, mcp-siebel
and the Siebel mock (WP2), and the sign-in (WP3): OIDC authorization code +
PKCE through Keycloak, server-side sessions with encrypted tokens, refresh and
logout, served together with the UI at `https://chat.localhost`, and the chat
back end (WP4): MCP client, OpenAI-compatible and Anthropic providers, the agent
loop with confirmation for non-read-only tools, streamed turns (SSE) and stored
conversations. The chat UI, guardrails and the evaluation tooling follow in later
work packages.

## Layout

```
backend/    Python 3.12 / FastAPI — the BFF (package "mcp-siebel-harness")
frontend/   TypeScript / Next.js (static export) + Tailwind — the chat UI
deploy/     container stack (WP2): compose.yaml, Traefik, Keycloak example
            realm, Siebel mock, certificates
eval/       evaluation suites and ground-truth scripts (WP8)
```

## Quick start

The local stack (WP2): Traefik, the example Keycloak with its Postgres and
one-shot realm setup, mcp-siebel (oauth2 mode) and the Siebel mock (behind
Traefik's internal entrypoint only), the harness and a scripted LLM mock (no
API key needed; a real provider is set in `.env`). For a customer's own
Keycloak instead of the example one, a real Siebel, or a PoC server with a
domain, see [`docs/harness/deploy-poc.md`](../docs/harness/deploy-poc.md)
(`make up-customer-idp`; the guide for the customer's IT is
[`docs/keycloak-integration.md`](../docs/keycloak-integration.md)).

```bash
brew install mkcert                       # once; on Linux see the mkcert README
mkcert -install                           # once, in a real terminal (trusts *.localhost in browsers)
cp harness/deploy/.env.example harness/deploy/.env   # fill in every change-me
#   (HARNESS_ENCRYPTION_KEY must be a Fernet key — the .env.example shows the one-liner)
make certs && make up
curl --cacert harness/deploy/certs/rootCA.pem https://auth.localhost/realms/siebel-example
KC_SAMPLE_PASSWORD=... uv run python harness/eval/external_mcp_client.py --user cable
#   → the full external-client flow: discovery, PKCE sign-in, token, tool calls
# the sign-in as a browser does it (login, session cookie, /api/me, logout):
KC_SAMPLE_PASSWORD=... uv run python harness/eval/bff_login_check.py --user cable
# a chat turn with a tool call, streamed, as two users (different Siebel data):
KC_SAMPLE_PASSWORD=... uv run python harness/eval/chat_turn_check.py --user cable --other-user ccheng
make down
```

Open `https://chat.localhost` in a browser: it sends you to Keycloak, and back
signed in (users `cable`, `ccheng`, `mnash`; password `KC_SAMPLE_PASSWORD`).

```bash
make test                 # harness backend + frontend checks
# backend alone:
cd backend && uv sync --extra dev && uv run python -m pytest -q
# frontend alone:
cd frontend && npm install && npm run build
```

## Separation rules (binding)

- The harness **never imports** `mcp_siebel`; it talks to the server only
  through the public MCP interface (Streamable HTTP), like any other client.
- The server **never imports** the harness, and nothing under `harness/`
  ships with the server wheel. Both directions are pinned by tests
  (`tests/test_harness_separation.py` in the server suite,
  `backend/tests/test_separation.py` here).
- No credentials or tokens reach the browser, the model, tool arguments or
  the logs. Tokens stay server-side, encrypted at rest; the browser holds an
  HttpOnly session cookie only.
- The harness guardrails **narrow** what the model may do; they never widen
  what the server allows. Siebel still enforces data rights.

## Attribution

The evaluation suites and the behavioural model of the chat (confirmation
before non-read-only tools, round limits, frozen tool lists) derive from the
harness of the first customer test, which its author kindly shared with us.
(The ported prompt suites land in `eval/` in a later work package; publishing
them under MIT is open item O1 of the release plan.)
