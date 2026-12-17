# The OAuth2 token flow behind mcp-siebel

This page walks through the complete flow of an MCP call in `oauth2` mode:
how a client discovers the server, how the person signs in, how mcp-siebel
verifies the forwarded token locally, how it obtains a Siebel token for that
person (token exchange or forward), and how Siebel introspects the token and
applies record-level visibility. The names of the Keycloak objects involved
are examples; the full list with recommended settings is the guide for
identity teams: [docs/keycloak-integration.md](keycloak-integration.md).

```mermaid
sequenceDiagram
    autonumber
    actor U as User (browser)
    participant C as MCP client<br/>(ChatGPT, mcp-remote, host app)
    participant E as Edge<br/>(reverse proxy, TLS)
    participant M as mcp-siebel
    participant K as Keycloak
    participant AI as Siebel AI<br/>(REST inbound)
    participant OM as Siebel Object Manager<br/>(SSO mode)

    rect rgb(240, 240, 240)
    Note over C,K: Discovery
    C->>E: POST /mcp (no token)
    E->>M: forwarded
    M-->>C: 401 WWW-Authenticate: Bearer resource_metadata=...
    C->>M: GET /.well-known/oauth-protected-resource/mcp
    M-->>C: resource = MCP URL, authorization_servers = Keycloak realm
    C->>K: GET /.well-known/openid-configuration
    K-->>C: authorize, token and jwks endpoints
    end

    rect rgb(228, 240, 228)
    Note over U,K: Sign-in: authorization code + PKCE (S256)
    C->>U: open browser
    U->>K: /auth?client_id, redirect_uri, scope=mcp:siebel,<br/>code_challenge, state
    K->>U: login page (password, MFA if configured)
    U->>K: credentials (at the IdP only)
    K-->>C: redirect with code + state
    C->>K: POST /token (code, code_verifier)
    K-->>C: access token (JWT) + refresh token
    Note right of K: JWT claims: iss, sub,<br/>aud = [MCP URL, mcp-siebel],<br/>scope, exp, siebel_user
    end

    rect rgb(228, 228, 240)
    Note over C,M: Tool call with local JWT validation
    C->>E: POST /mcp, Authorization: Bearer JWT
    E->>M: bearer forwarded unchanged,<br/>identity headers stripped
    M->>K: GET jwks (only on cache miss / unknown kid)
    K-->>M: public keys
    Note over M: verify JWT locally: signature, iss, aud,<br/>exp/nbf, scope, typ=Bearer, sub present.<br/>Principal = (iss, sub, client_id) → session
    end

    rect rgb(240, 228, 228)
    Note over M,K: Per-user Siebel token
    alt strategy token_exchange (recommended)
        M->>K: POST /token grant_type=token-exchange,<br/>subject_token=JWT, audience=siebel-rest,<br/>client authentication as mcp-siebel
        K-->>M: Siebel token (JWT, aud=siebel-rest, same sub)
        Note over M: verify: same sub, expected audience,<br/>exp ≤ inbound exp, no scope growth.<br/>Cached per inbound token
    else strategy forward
        Note over M: does the inbound JWT's aud contain siebel-rest?<br/>Then reuse the same token unchanged
    end
    end

    rect rgb(240, 240, 228)
    Note over M,OM: Siebel call as the person
    M->>AI: GET /siebel/v1.0/data/{BO}/{BC}...<br/>Authorization: Bearer Siebel token
    AI->>K: POST /token/introspect (introspection client)
    K-->>AI: active=true, login claim (e.g. siebel_user)
    AI->>OM: request in the context of that Siebel login<br/>(SSO security adapter, trust token)
    Note over OM: responsibilities, positions,<br/>record-level visibility
    OM-->>AI: only the records visible to that person
    AI-->>M: 200 + data
    end

    rect rgb(238, 238, 238)
    Note over C,K: Refresh and revocation
    Note over C,K: token expired: the client refreshes its JWT,<br/>mcp-siebel exchanges again on the next call.<br/>Keycloak session ended: introspection returns active=false,<br/>Siebel answers 401 — no fallback to any other account.
    end
```

## Which Keycloak client appears where

Every step above runs in the name of one of the Keycloak objects (example
IDs; see [docs/keycloak-integration.md](keycloak-integration.md) for the
full table and the settings):

| Step | Keycloak client (example ID) | Its role at that step |
|---|---|---|
| Sign-in: authorization code + PKCE | the user-facing client — `harness` (browser chat), `mcp-chatgpt`, `mcp-desktop` (external MCP clients) or the host application's client | The client the person signs in with; its client ID and redirect URI appear in the authorization request |
| Local JWT validation | none — only the realm's JWKS endpoint | mcp-siebel verifies the token with the realm's public keys; no client acts |
| Token exchange | `mcp-siebel` (the server's own confidential client, `auth.oauth2.downstream.client_id`) | Requesting client of the RFC 8693 exchange; authenticates with its secret and must be in the inbound token's `aud` |
| Siebel call | `siebel-rest` | Not a caller — the audience of the exchanged token (`auth.oauth2.downstream.audience`) |
| Token introspection at Siebel | `siebel-introspect` | Confidential client used by the Siebel Application Interface to introspect every incoming token |
| Refresh | the user-facing client again | The client (or the BFF holding its tokens) refreshes the access token; mcp-siebel never refreshes for the user |
