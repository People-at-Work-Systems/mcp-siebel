# Harness architecture

The harness (`harness/`) is a reference host application for mcp-siebel: a
browser chat that signs people in through an OIDC provider and talks to the
MCP server **as that person**. It is example code meant to be read. This page
describes how the parts fit; the pages next to it cover configuration,
guardrails, deployment, host integration and evaluation.

## Separation from the server

- The harness **never imports** `mcp_siebel`. It reaches the server only
  through the public MCP interface (Streamable HTTP at `/mcp`), like any other
  client.
- The server **never imports** the harness, and nothing under `harness/` is in
  the server wheel.
- Both directions are pinned by tests (see [`CLAUDE.md`](../../CLAUDE.md)).
- The server has no sign-in logic. Signing in is the host's job — here, the
  harness's — and the person's access token is what reaches the server.

## Containers and routes

```mermaid
flowchart LR
  B[Browser] -->|https chat.DOMAIN| T[Traefik]
  X[External MCP client<br/>ChatGPT, Claude, mcp-remote] -->|https mcp.DOMAIN/mcp| T
  T -->|chat.DOMAIN| H[harness<br/>FastAPI BFF + Next.js static UI]
  T -->|auth.DOMAIN| K[Keycloak example<br/>or customer IdP]
  T -->|mcp.DOMAIN /mcp, /.well-known/oauth-protected-resource| M[mcp-siebel<br/>oauth2 mode]
  H -->|MCP Streamable HTTP<br/>Bearer = user token| M
  H -->|OIDC code + PKCE, refresh| K
  H -->|LLM API| L[LLM provider<br/>OpenAI-compatible or Anthropic<br/>or llm-mock]
  M -->|JWKS, token exchange| K
  M -->|Bearer = Siebel token| S[Siebel mock<br/>or real Siebel REST]
  S -->|token introspection| K
  K --- KDB[(Postgres for Keycloak)]
  H --- HDB[(SQLite volume)]
```

| Piece | Where | Role |
|---|---|---|
| Traefik | `harness/deploy/traefik/` | The edge. TLS (mkcert locally, ACME for a PoC), HTTP→HTTPS redirect, strips client-supplied identity headers, security headers on `chat`. Routes `/mcp` and the protected-resource metadata of mcp-siebel only — `/health`, `/metrics` and the REST routes are never published. |
| Harness (BFF + UI) | `harness/backend`, `harness/frontend` | One container: FastAPI serves the API at `/api`, the sign-in at `/auth` and the static Next.js export at `/`. |
| Keycloak + Postgres | `harness/deploy/keycloak/` | The example identity provider (realm `siebel-example`). Absent with the `customer-idp` profile. |
| mcp-siebel | `harness/deploy/mcp-siebel/` | The server in `oauth2` mode (token exchange), built from this repository. |
| Siebel mock | `harness/deploy/siebel-mock/` | Stands in for Siebel REST: introspects every bearer token at Keycloak, serves per-user data, refuses token-less and `SBL_USER`-only requests. Reachable on the internal network only. |
| llm-mock | `harness/deploy/llm-mock/` | A scripted OpenAI-compatible model, so the stack and the tests need no API key. |

Inside the stack, the public hostnames resolve to Traefik on the internal
network, so the OIDC issuer is the same URL for browsers and containers.

## Request flow

1. The browser opens `https://chat.<domain>`. With no session, `/api/me`
   answers 401 and the UI goes to `/auth/login`.
2. `/auth/login` starts authorization code + PKCE (S256) with `state` and
   `nonce` kept server-side; the person signs in **at the IdP** (password, MFA).
3. `/auth/callback` checks `state`, exchanges the code (the harness is a
   confidential client), validates the ID token and the access token, stores the
   tokens server-side — encrypted at rest (Fernet) — and sets an HttpOnly,
   Secure, SameSite=Lax `__Host-` session cookie.
4. A message goes to `POST /api/conversations/{id}/messages`. The guardrails
   run first (rate limit, role, topic filter — see [guardrails.md](guardrails.md)),
   then the agent loop: system prompt = the server's instructions + the
   harness prompt; the tool list is the server's, narrowed by role.
5. For each tool call the model makes: the role policy is checked again; a tool
   that is not `readOnlyHint: true` waits for the person's confirmation in the
   chat; the call goes to mcp-siebel with `Authorization: Bearer <the person's
   access token>` (refreshed when close to expiry); an audit row is written; the
   result, cut to a size limit, goes back to the model. The loop stops at the
   round limit.
6. Text, tool calls and confirmation requests stream to the browser as
   Server-Sent Events in the body of the POST; the conversation is stored.
7. Logout deletes the server session and tokens and ends the IdP session.

mcp-siebel then does what it always does behind an edge: verifies the token
(issuer, signature, audience, scope, expiry), binds the session to the person,
obtains the Siebel token (RFC 8693 exchange or forward) and calls Siebel REST
with it. Siebel enforces visibility. See
[`docs/oauth2_token_exchange.md`](../oauth2_token_exchange.md).

## Backend modules

`harness/backend/src/mcp_siebel_harness/`:

| Module | What it does |
|---|---|
| `config.py` | `HarnessSettings` (JSON file + environment), fail-closed secret rules, `validate_for_serving`. See [configuration.md](configuration.md). |
| `auth/` | `AuthService` (login, callback, refresh, logout), OIDC discovery and JWT verification, CSRF check for state-changing calls. |
| `store/` | SQLite: sessions (tokens encrypted), conversations, audit rows. `crypto.py` holds the Fernet wrapper. |
| `mcp_client.py` | `McpSession`: Streamable HTTP client with a token provider called on every request. One session per chat turn. |
| `llm/` | Provider adapters (`openai_compat`, `anthropic`) over plain HTTP; five fixed error kinds. |
| `agent.py` | `run_turn`: the tool loop, confirmation, limits, truncation of tool results. |
| `chat.py` | `ChatService`: guards, frozen tool list per conversation, SSE stream, persistence. |
| `guardrails/` | Role policy, topic filter (rules, optional classifier), rate limiter. |
| `audit.py` | Audit log and retention. |
| `api/` | `/api/me`, `/api/conversations…`, `/api/admin/audit`. |
| `app.py`, `main.py` | App factory (`no-store` headers, `/health`, static UI mount) and entry point. |

The frontend (`harness/frontend/`) is a static export: chat with streaming,
Markdown tables (images are never rendered), tool cards, the confirmation
dialog (Escape declines), the conversation list, the admin audit page, English
and German.

## Design decisions worth knowing

- **Tokens never leave the server side.** The browser has a session cookie
  only; the model and the logs never see a token; tool arguments carry no
  credentials (the server's loader forbids such properties).
- **Per-turn MCP session, frozen tool list.** The server's instructions and
  tool list are read once per conversation and stored with it, so a hot-reload
  of the server's spec does not change what an open conversation offers. The
  role policy is applied per turn to that list, so a role change takes effect
  without a new conversation.
- **The harness only narrows.** Role policy, topic filter and limits restrict
  what the model may do; they never grant anything the server and Siebel do not.
- **One worker.** The rate limiter and the pending confirmations are in
  memory, so the harness runs as a single uvicorn worker. Fine for a reference
  implementation; a multi-worker deployment needs a shared store for both.
- **PoC grade.** No high availability, no backups, no hardening beyond what is
  written in these pages.
