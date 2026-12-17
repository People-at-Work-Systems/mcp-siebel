# Edge sandbox (local reference setup)

A docker-compose reference setup so the whole personal-sign-in path can be
exercised **locally, before any customer session**:

```
MCP client (mcp-remote) ──► edge proxy ──► mcp-siebel ──► siebel-mock
        PKCE login at Keycloak            token exchange at Keycloak
```

Everything here is a **dev/test aid**: placeholders only, no productive realm
exports, never part of the server package (`src/mcp_siebel` does not import
anything from `dev/`, pinned by the packaging-boundary test).

## Contents

| Path | Purpose |
|---|---|
| `docker-compose.yml` | Keycloak + edge proxy + mcp-siebel + Siebel mock |
| `keycloak/realm-placeholder.json` | Placeholder realm: clients `mcp-siebel` (confidential, token exchange), `edge-client` (public, PKCE), audience mappers for the MCP and Siebel audiences |
| `siebel_mock.py` | Minimal Siebel REST mock (two users with different visibility; see its security note — it does not do real introspection) |
| `config.json` | The consolidated configuration file mounted into mcp-siebel (oauth2 mode; https issuer = the compose Keycloak). **Caveat:** as shipped it points `base_url` at the plain-http Siebel mock, which the oauth2 startup rules refuse — put TLS on the mock (or run the sandbox in `sso_header` mode) before `docker compose up` |

## Running

```bash
docker compose up --build
# Keycloak   https://localhost:8443  (realm: sandbox)
# mcp-siebel https://localhost:8444  (behind the edge)
# siebel     http://siebel-mock:8490  (compose network only)
```

Then point an MCP client at the edge with `mcp-remote` (see
`docs/mcp-clients.md`), log in as one of the sandbox users, and run a
protected read: the displayed user must be the logged-in person, and the
Siebel mock's `/.who` endpoint shows the subject that arrived downstream.

## What this proves locally

- the edge forwards the user's token and the server verifies it (401 without it),
- the token exchange mints a person-specific Siebel token,
- two users with different visibility get different records,
- a session id alone grants nothing; a foreign principal gets 404.

Live acceptance against a real Siebel is a separate step — see the acceptance
report template and the ROADMAP 0.2.3 release acceptance. This sandbox
result is marked "lokal belegt", never "beim Kunden belegt".
