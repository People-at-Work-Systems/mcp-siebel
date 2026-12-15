# Auth configuration (`SIEBEL_AUTH_CONFIG`)

mcp-siebel authenticates to Siebel in one of two modes, selected by a JSON
configuration file. The file is read **once at startup** and never
hot-reloaded — a mode change at runtime would be a security risk. Unknown
fields are an error. Every startup rule below is fail-closed: an unsafe
combination refuses to start, not warn-and-run.

Without `SIEBEL_AUTH_CONFIG` the server keeps the 0.2.2 behaviour
(`sso_header`, treated as `dev`) and logs a prominent warning. Existing
installations stay runnable.

| Mode | What it does | Environments |
|---|---|---|
| `sso_header` | The 0.2.2 behaviour: a trusted header (`SIEBEL_SSO_HEADER`, default `SBL_USER`) carries a username Siebel accepts without IdP verification. **Evaluation, development and test only.** | `dev` only |
| `oauth2` | Every request must carry the user's OAuth2 access token, forwarded by your OAuth edge. The server verifies it itself and obtains a per-user Siebel token; every downstream call runs as that person. | `dev` and `prod` |

Pass the path via `SIEBEL_AUTH_CONFIG` or `mcp-siebel-http --auth-config <path>`.
Validate a file against the shipped schema
(`src/mcp_siebel/specs/auth_config.schema.json`, referenced through `"$schema"`).

## Example A — development with the SSO header

```json
{
  "$schema": "https://raw.githubusercontent.com/People-at-Work-Systems/mcp-siebel/main/src/mcp_siebel/specs/auth_config.schema.json",
  "version": 1,
  "environment": "dev",
  "mode": "sso_header",
  "sso_header": {
    "header_name": "SBL_USER",
    "user_source": "authenticate_tool"
  }
}
```

`sso_header.user_source`: `authenticate_tool` (the username arrives as a
session-tool argument, as in 0.2.2) or `edge_header` together with
`edge_header_name` (a username a dev edge set after verifying the person,
e.g. `X-Forwarded-Preferred-Username`).

## Example B — production with OAuth2 behind the edge

```json
{
  "$schema": "https://raw.githubusercontent.com/People-at-Work-Systems/mcp-siebel/main/src/mcp_siebel/specs/auth_config.schema.json",
  "version": 1,
  "environment": "prod",
  "mode": "oauth2",
  "oauth2": {
    "issuer": "https://idp.example.com/realms/example",
    "inbound": {
      "token_header": "Authorization",
      "audience": "https://mcp.example.com/mcp",
      "required_scopes": ["mcp:siebel"],
      "clock_skew_seconds": 30,
      "jwks_cache_seconds": 300,
      "publish_resource_metadata": true
    },
    "downstream": {
      "strategy": "token_exchange",
      "client_id": "mcp-siebel",
      "client_secret_env": "SIEBEL_OAUTH_CLIENT_SECRET",
      "audience": "siebel-rest"
    },
    "identity": {
      "login_claim": "preferred_username"
    }
  }
}
```

## Fields

### Top level

| Field | Meaning |
|---|---|
| `version` | Must be `1`. |
| `environment` | `dev` or `prod`. |
| `mode` | `sso_header` or `oauth2`. The matching block (`sso_header` / `oauth2`) is required; a mismatched block is an error. |

### `sso_header` (mode `sso_header`)

| Field | Meaning |
|---|---|
| `header_name` | The trusted header name, default `SBL_USER` (must match `SIEBEL_SSO_HEADER`). |
| `user_source` | `authenticate_tool` or `edge_header`. |
| `edge_header_name` | Required with `edge_header`. |

### `oauth2.inbound` — verification of the edge-forwarded token

| Field | Meaning |
|---|---|
| `token_header` | `Authorization` (Bearer) or the name of a forwarding header whose raw value is the token. |
| `audience` | The audience this server accepts (an absolute http(s) URL — it is compared as the RFC 8707 resource and published in RFC 9728 metadata). ID tokens and tokens for other audiences are rejected. |
| `required_scopes` | Every scope listed must be present in the token. |
| `clock_skew_seconds` | Leeway for `exp`/`nbf`, default 30. |
| `jwks_cache_seconds` | JWKS cache lifetime, default 300. An unknown `kid` forces one rate-limited reload — rotated keys show up, floods don't hammer the IdP. |
| `publish_resource_metadata` | Publish RFC 9728 protected-resource metadata (and the `WWW-Authenticate` challenge's `resource_metadata`). Turn off when the edge handles MCP authorization itself. |

### `oauth2.downstream` — the per-user Siebel token

`strategy` is **required with no default**; the deployment must choose:

| Strategy | Behaviour |
|---|---|
| `token_exchange` | The server exchanges the current request's token for a Siebel-audience token at the IdP (RFC 8693), authenticating its confidential client (`client_id` + the secret in the env var named by `client_secret_env` — never in the file). The exchange result is verified: same `sub`, expected audience, no lifetime or scope growth. The cleanest audience separation. |
| `forward` | The edge already issued a token for Siebel; the server verifies the Siebel audience is in it and sends it unchanged. The weaker separation — one token is valid for two targets — named as such in `docs/deployment-edge.md`. |

On any exchange/verification failure there is **no fallback**: no SSO header,
no shared account, no technical user — the Siebel call simply does not happen.

### `oauth2.identity`

| Field | Meaning |
|---|---|
| `login_claim` | Claim used for display and the responsibility self-lookup only (`preferred_username` by default). Which Siebel user acts is decided by Siebel from the introspected token, never by this claim. |
| `resolver` | Optional `module:attr` to a host-supplied inbound identity resolver. In `oauth2` mode verification always runs before it, so a custom resolver can only remap claims. |

## Startup rules (fail closed)

| Condition | Result |
|---|---|
| `environment=prod` and `mode=sso_header` | Refuses to start |
| `mode=oauth2` and issuer, token endpoint or `SIEBEL_BASE_URL` not HTTPS | Refuses to start |
| `mode=oauth2` and `SIEBEL_VERIFY_TLS=false` | Refuses to start in `prod`; warning in `dev` (prefer `SIEBEL_CA_BUNDLE` with verification on) |
| `mode=oauth2` and `SIEBEL_DEMO_ENABLED=true` | Refuses to start |
| stdio entry point (`mcp-siebel`) and `mode=oauth2` | Refuses to start — stdio is a development/test transport using the SSO header |
| `mode=oauth2` and the secret env named by `client_secret_env` unset/empty | Refuses to start |
| `mode=oauth2` and the session tool in the tool spec has input properties | The properties are forced away on every load (an operator spec cannot weaken the mode); callers supplying them get a validation error |
| `mode=oauth2` and `MCP_API_TOKEN`/`SIEBEL_API_TOKEN` set | Warning: ignored, grants nothing |
| `environment=prod` and `strategy=forward` | Warning with a pointer to the operations handbook |

Secrets are referenced by environment-variable name (`client_secret_env`),
never stored in the file; error messages name field paths, never values.

## What is *not* in this file

Connection and tuning values (`SIEBEL_BASE_URL`, `SIEBEL_CA_BUNDLE`,
`SIEBEL_VERIFY_TLS`, timeouts, page sizes, `SIEBEL_TOOLS_SPEC_PATH`) stay in
environment variables — this file controls identity and sign-in only.
