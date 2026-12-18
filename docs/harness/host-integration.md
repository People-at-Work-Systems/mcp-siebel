# Integrating a host application

Until 0.2.2 a host application signed a user in to Siebel by calling the
`authenticate` tool with the user's username and password. That tool is gone
(0.2.3): it put credentials into model-visible tool arguments. Signing in is now
the **host's** job, and the host calls mcp-siebel **as the person** with the
person's own access token.

This page describes the pattern for a host such as UnifiedCRM, with pointers into
the harness, which implements it end to end as a reference. The harness is
example code: read it, copy the ideas, not necessarily the code. Changes to a
host belong in the host's repository.

## The pattern

1. **Sign users in with your own confidential OIDC client** (authorization code +
   PKCE S256) against the same identity provider mcp-siebel trusts. Credentials
   are typed at the IdP only; the host never sees a password.
   — `auth/service.py`: `AuthService.begin_login`, `complete_login`.
   The client is "K5" in [`docs/keycloak-integration.md`](../keycloak-integration.md).
2. **Make the token fit the server.** The access token must carry mcp-siebel's
   **audience** and the **required scope**, and the claim that holds the Siebel
   login. In the example realm that is the `mcp:siebel` client scope (default on
   the host's client) and the `siebel_user` mapper. The host does not exchange
   tokens itself unless it wants to; the *server* does the exchange for Siebel.
3. **Keep tokens server-side.** Store access and refresh token on the host's
   server, encrypted at rest, keyed by a random session id in an HttpOnly,
   Secure, `SameSite=Lax` cookie (`__Host-` prefixed). Hash the session id before
   storing it. The browser never holds a token.
   — `store/sessions.py`, `crypto.py` (`TokenCipher`, Fernet), `auth/router.py`.
4. **Call mcp-siebel with the person's token.**
   - **MCP (Streamable HTTP at `/mcp`)** — what the harness does. Send
     `Authorization: Bearer <access token>` on **every** request, taken from a
     provider that returns the current token, so a long tool loop never uses a
     stale copy. — `mcp_client.py`: `McpSession`, `_BearerAuth`.
   - **REST `POST /tools/{name}`** — for a host that does not speak MCP. In
     `oauth2` mode the surface is bearer-guarded and sessions are bound to the
     principal; the body carries only `{"arguments": {...}}` (a `session_id` is
     rejected with 400). Same token, same audience.
   In both cases the server verifies the token itself (issuer, signature,
   expiry, audience, scope), obtains the Siebel token, and Siebel applies the
   person's visibility.
5. **Refresh before expiry.** Refresh behind the session when the access token is
   close to expiring; end the session when the IdP refuses the refresh; keep it
   when the IdP is merely unreachable and the token is still valid.
   — `AuthService.fresh_access_token`, `_refresh`.
6. **Never pass credentials or tokens to the model.** Not in the prompt, not in
   tool arguments (the server's spec loader rejects properties named like
   credentials or session ids), not in logs. The system prompt may tell the model
   that sign-in is handled outside the conversation.
   — `prompts/harness-system.md`.
7. **Sign out properly.** Delete the server session and tokens, then end the IdP
   session (POST to the IdP's logout endpoint with the refresh token, then
   redirect). — `AuthService.logout`.

## Things a host should also do

- **Narrow by role.** Read the person's roles from the token and offer only the
  tools they may use; confirm in the UI before any tool that is not
  `readOnlyHint: true`. The tool list carries the annotations.
  — `guardrails/policy.py` (`filter_tools`), `agent.py` (`_run_tool`), the dialog
  in `frontend/src/`.
- **Bound what reaches the model.** Cut tool results to a size limit and tell the
  model when it was cut; cap tool rounds per turn.
- **Audit tool calls** with a secret-free argument summary. — `audit.py`.
- **Render model output safely.** Markdown tables yes, images no (an image URL the
  model emits makes the browser call an arbitrary host).
- **CSRF.** A cookie-authenticated API needs a CSRF check on state-changing
  calls. — `auth/csrf.py`.

## What the host does *not* need

- No Siebel credentials, no technical user. The server never falls back to a
  shared identity: a request without a valid person token fails.
- No session endpoints and no session ids — the server creates sessions for the
  verified person.
- No sign-in code in the server — there is no login, redirect or callback
  endpoint in mcp-siebel.

## Checklist for a new host

- [ ] A confidential client at the IdP with exact redirect URIs, PKCE required, no
      direct access grants.
- [ ] Its tokens carry the MCP audience, the `mcp:siebel` scope and the Siebel
      login claim (verify by decoding one; `harness/eval/idp_verify.py` does this
      against any IdP).
- [ ] Tokens stored server-side and encrypted; the browser holds a session cookie
      only.
- [ ] The bearer token is read per request from the live session.
- [ ] Refresh and logout behave as above.
- [ ] No token or credential in model input, tool arguments or logs.
- [ ] Roles and confirmation are enforced by the host, not only by the prompt.

Setting up the IdP side for a customer: [`docs/keycloak-integration.md`](../keycloak-integration.md).
How the server verifies and exchanges: [`docs/oauth2_token_exchange.md`](../oauth2_token_exchange.md)
and [`docs/deployment-edge.md`](../deployment-edge.md).
