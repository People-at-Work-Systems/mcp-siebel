# mcp-siebel harness

A lightweight **reference implementation** of how a host application signs
people in and talks to [mcp-siebel](../README.md) as that person: a browser
chat behind an OIDC provider (Keycloak by default), a FastAPI
backend-for-frontend that holds the tokens, and extended guardrails on top of
the server's own. It is PoC-grade example code — meant to be read and
understood, not a product.

The harness replaces the pattern of the `authenticate` tool removed in
mcp-siebel 0.2.3: signing in is the host's job, never a tool call.

Status: **under construction (release 0.3.0)**. Work package 1 of the release
plan is done — the backend skeleton (configuration, app factory, health
endpoint) and the frontend skeleton (static export, English/German UI
strings). The container stack, sign-in, chat and evaluation tooling follow in
later work packages.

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
Traefik's internal entrypoint only). The harness container, the LLM mock and
the profiles for a real Siebel / a customer IdP / a PoC domain follow in
later work packages.

```bash
brew install mkcert                       # once; on Linux see the mkcert README
mkcert -install                           # once, in a real terminal (trusts *.localhost in browsers)
cp harness/deploy/.env.example harness/deploy/.env   # fill in every change-me
make certs && make up
curl --cacert harness/deploy/certs/rootCA.pem https://auth.localhost/realms/siebel-example
KC_SAMPLE_PASSWORD=... uv run python harness/eval/external_mcp_client.py --user cable
#   → the full external-client flow: discovery, PKCE sign-in, token, tool calls
make down
```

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
