# Deployment behind an OAuth edge

mcp-siebel is meant to run **behind an OAuth-enabled edge and never exposed
directly**. The edge authenticates the person; Siebel decides what that person
may see and do; mcp-siebel carries the edge's verified identity through to
Siebel unchanged.

```
MCP client ──► OAuth edge ──(user's access token)──► mcp-siebel ──(user's Siebel token)──► Siebel AI ──introspect──► IdP
                authenticates                     verifies token,        OAuth-Introspection     enforces visibility
                the person                        token exchange / forward
```

A host application that authenticates its own users (e.g. against Keycloak)
and calls mcp-siebel over the REST surface is an edge in this sense as well.

## What the edge must do

Depends on the Siebel-side mode (see the `auth` section in
[docs/configuration.md](configuration.md)):

- **oauth2 mode** — forward the person's **access token** (`Authorization:
  Bearer …` or a configured forwarding header). An identity header without
  a token is not enough: mcp-siebel verifies the token itself (issuer,
  signature, expiry, audience, scopes) *even behind the edge*. The edge must
  make sure clients reach mcp-siebel only through it, and must strip
  client-supplied copies of any forwarding header it sets. A pure
  browser-cookie login (e.g. oauth2-proxy's default mode) is **not** enough
  for MCP clients such as Claude Desktop or `mcp-remote` — they present
  Bearer tokens, so the edge must run in bearer/forward-auth mode.
- **sso_header mode** (dev only) — the server acts as the one configured
  development user (`SIEBEL_SSO_DEV_USER`); no inbound identity is needed or
  accepted.

If the edge passes MCP discovery through to the server, mcp-siebel publishes
its RFC 9728 protected-resource metadata (`/.well-known/oauth-protected-resource/mcp`)
and answers unauthenticated requests with `401` +
`WWW-Authenticate: Bearer resource_metadata=…`. If the edge handles MCP
authorization itself, turn that off (`publish_resource_metadata: false`).

## Reference setups (placeholders — no productive realm data)

### (a) Keycloak + reverse proxy

- Keycloak realm with the OAuth2 clients below; the reverse proxy (nginx,
  Apache, IIS) forwards `Authorization` and terminates TLS.
- mcp-siebel config: `issuer` = realm URL, `token_header: Authorization`.

### (b) nginx + oauth2-proxy (bearer mode)

- Run oauth2-proxy with `--pass-authorization-header` (forward the bearer
  token; the standard cookie flow alone does not serve MCP clients).
- nginx proxies to mcp-siebel and strips client-supplied
  `X-Forwarded-Access-Token` style headers before oauth2-proxy sets them.

### (c) LiteLLM or a custom gateway

- A gateway that authenticates users (Keycloak/OIDC) and attaches their
  token to backend requests. Verify for the exact version in use that the
  **user's** token is forwarded to MCP backends, not a service token.
- A host application with its own login (backend → router → mcp-siebel)
  forwards the logged-in user's token and includes the configured MCP
  audience in it (audience mapper on its client, or a token exchange in the
  host). That change belongs to the host's repository, not this one.

### (d) Traefik (the reference stack)

The harness stack (`harness/deploy/`) uses Traefik as the edge and is the
worked example in this repository. The parts that matter for mcp-siebel, from
`harness/deploy/traefik/dynamic/` (hostnames shown are the local ones):

```yaml
http:
  middlewares:
    # Only the edge may assert identity: drop client-supplied copies.
    strip-identity-headers:
      headers:
        customRequestHeaders:
          SBL_USER: ""
          X-Forwarded-User: ""
          X-Forwarded-Access-Token: ""
          X-Auth-Request-User: ""
          SM_USER: ""
          OAM_REMOTE_USER: ""
  routers:
    # Publish ONLY the MCP transport and its RFC 9728 metadata.
    mcp:
      rule: "Host(`mcp.example.org`) && PathPrefix(`/mcp`)"
      entryPoints: [websecure]
      service: mcp-siebel
      tls: true
      middlewares: [strip-identity-headers]
    mcp-metadata:
      rule: "Host(`mcp.example.org`) && PathPrefix(`/.well-known/oauth-protected-resource`)"
      entryPoints: [websecure]
      service: mcp-siebel
      tls: true
      middlewares: [strip-identity-headers]
  services:
    mcp-siebel:
      loadBalancer:
        servers:
          - url: "http://mcp-siebel:8201"
```

Points to copy:

- Traefik forwards the client's `Authorization: Bearer …` untouched; the
  server verifies it. This edge authenticates nothing itself — the MCP client
  (or the harness) signs the person in at the IdP.
- `/health`, `/metrics` and the REST routes have **no router**, so they are not
  reachable from outside.
- Do **not** attach Traefik's `buffering` middleware to routes that stream (MCP
  Streamable HTTP, the harness's server-sent events): it reads whole bodies
  before forwarding. Without it, Traefik streams.
- TLS: mkcert locally; ACME (Let's Encrypt) for a public domain — see
  [docs/harness/deploy-poc.md](harness/deploy-poc.md), which labels what has and
  has not been run.
- A Siebel mock or a real Siebel stays on the internal network only.

## Keycloak steps (test realm — placeholders only)

The client IDs below are examples. `mcp-siebel` is the example ID of the
**server's own confidential client** — the one configured as
`auth.oauth2.downstream.client_id` — and it must match the Keycloak client
your deployment creates, whatever you name it. The complete list of objects
(K1–K9), the settings per object, the verification steps and the
troubleshooting table live in the guide for identity teams:
[docs/keycloak-integration.md](keycloak-integration.md).

1. Client `mcp-siebel` (confidential): target audience of the inbound token
   and the requesting client of the token exchange. Enable **standard token
   exchange**, no refresh tokens from the exchange.
2. Client scope `mcp:siebel` (optional) with two audience mappers:
   *Included Custom Audience* = the configured MCP audience (URL), and
   *Included Client Audience* = `mcp-siebel` (Keycloak requires the
   requesting client in `aud` for the exchange). Where available, the
   experimental `resource-indicators` feature (RFC 8707) is an alternative.
3. Client `siebel-rest` as the exchange target, with a mapper so it can be
   filtered by `audience`; the login claim per the identity mapping (G5).
4. Edge/MCP client: public with PKCE (or confidential at the edge), exact
   redirect URIs. The client performs the authorization-code + PKCE flow —
   mcp-siebel never runs a browser flow itself.
5. Pairwise subjects: if configured, agree the stable mapping key with both
   the IdP and Siebel owners.
6. Siebel scopes as **default** client scopes. MCP clients (ChatGPT among
   them) request only the scopes in the server's `scopes_supported`, never
   the Siebel ones. The Siebel scopes (`data`, `service`, `workspace`, one per
   first path segment the tools call) must therefore be default client
   scopes on the client the user signs in with, next to the mapper that
   puts the Siebel login in the token. Otherwise Siebel rejects the
   forwarded token.

## Siebel checklist

- Siebel REST Inbound with the Application Interface in **OAuth
  (introspection)** mode; Object Manager and security adapter in **SSO
  mode**. See Oracle's [Using OAuth with REST Inbound Web
  Services](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.10/szsec/c-Using-OAuth-with-REST-Inbound-Web-Services.html).
- An introspection client in the realm; the introspection-response field
  that becomes the Siebel login (identity mapping, including case —
  Keycloak stores usernames lower-case, Siebel logins are often
  upper-case).
- Confirm the mapping, the effective visibility and whether Siebel accepts
  tokens of the wrong audience (test N2 in the acceptance report). If it
  does, restrict network access to the Application Interface or put an
  audience-checking gateway in front.
- In `prod`, no network-reachable Application Interface may accept the SSO
  header without a token (test N1).
- Set `EnableAnonAccess=false` on the Application Interface REST profile
  mcp-siebel uses. With `true`, a request that arrives without a token runs
  as the anonymous user (e.g. GUESTCST) instead of failing. mcp-siebel always
  sends a token, but a misrouted or stripped header should fail closed.

## Local stack

The harness stack of release 0.3.0 (`harness/deploy/`, `make certs && make up`
from the repository root) replaced the old nginx-based `dev/edge-sandbox/`
(removed in 0.3.0): Traefik as the edge, an example Keycloak realm, mcp-siebel
and a Siebel mock that introspects every bearer token — so the whole path (edge
login → token verification → exchange → protected Siebel read per user) can be
exercised locally before any customer session. It is a test/dev aid only:
nothing in it is part of the server package, and no productive realm exports
are included. See [docs/harness/deploy-local.md](harness/deploy-local.md) and
[docs/harness/architecture.md](harness/architecture.md).

## `/health` behind a proxy

`/health` needs no token: with the default `health_detail: private`, its
detail (auth mode, environment, sessions, spec state) is shown only to
loopback callers or holders of `MCP_API_TOKEN`. Do not publish `/health`
through a proxy on the same host without `X-Forwarded-For` — the proxy's
own loopback address would unlock the detail for everyone. Either keep
`/health` off the proxy, pass the real client address through, or set
`health_detail: private` and verify the setup with a request from outside.
