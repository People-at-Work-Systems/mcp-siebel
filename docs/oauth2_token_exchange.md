```mermaid
sequenceDiagram
    autonumber
    actor U as Nutzer (Browser)
    participant C as MCP-Client<br/>(ChatGPT, mcp-remote)
    participant E as Edge<br/>(nginx, TLS)
    participant M as mcp-siebel
    participant K as Keycloak
    participant AI as Siebel AI<br/>(REST Inbound)
    participant OM as Siebel Object Manager<br/>(SSO-Modus)

    rect 
    Note over C,K: Discovery
    C->>E: POST /mcp (ohne Token)
    E->>M: weiterleiten
    M-->>C: 401 WWW-Authenticate: Bearer resource_metadata=...
    C->>M: GET /.well-known/oauth-protected-resource/mcp
    M-->>C: resource = MCP-URL, authorization_servers = Keycloak-Realm
    C->>K: GET /.well-known/openid-configuration
    K-->>C: authorize-, token-, jwks-Endpunkte
    end

    rect 
    Note over U,K: Anmeldung: Authorization Code + PKCE (S256)
    C->>U: Browser öffnen
    U->>K: /auth?client_id, redirect_uri, scope=mcp:siebel,<br/>code_challenge, state
    K->>U: Login-Seite (Passwort, ggf. MFA)
    U->>K: Zugangsdaten (nur beim IdP)
    K-->>C: Redirect mit code + state
    C->>K: POST /token (code, code_verifier)
    K-->>C: Access-Token (JWT) + Refresh-Token
    Note right of K: JWT-Claims: iss, sub, aud = [MCP-URL, mcp-siebel],<br/>scope, exp, siebel_user
    end

    rect 
    Note over C,M: Tool-Aufruf
    C->>E: POST /mcp, Authorization: Bearer JWT
    E->>M: Bearer unverändert weiter,<br/>Identitäts-Header entfernt
    M->>K: GET JWKS (nur bei Cache-Miss / unbekanntem kid)
    K-->>M: öffentliche Schlüssel
    Note over M: JWT lokal prüfen: Signatur, iss, aud, exp/nbf,<br/>Scope, typ=Bearer, sub vorhanden.<br/>Principal = (iss, sub, client_id) → Sitzung
    end

    alt Strategie token_exchange (empfohlen für Produktion)
        M->>K: POST /token grant_type=token-exchange,<br/>subject_token=JWT, audience=siebel-rest,<br/>Client-Authentisierung mcp-siebel
        K-->>M: Siebel-Token (JWT, aud=siebel-rest, gleicher sub)
        Note over M: prüfen: gleicher sub, Audience,<br/>exp ≤ Eingangs-exp, kein Scope-Zuwachs.<br/>Cache je Eingangs-Token
    else Strategie forward
        Note over M: aud des Eingangs-JWT enthält siebel-rest?<br/>Dann dasselbe Token weiterverwenden
    end

    rect 
    Note over M,OM: Siebel-Aufruf als die Person
    M->>AI: GET /siebel/v1.0/data/{BO}/{BC}...<br/>Authorization: Bearer Siebel-Token
    AI->>K: POST /token/introspect (Introspection-Client)
    K-->>AI: active=true, Login-Claim (z. B. siebel_user)
    AI->>OM: Anfrage im Kontext dieses Siebel-Logins<br/>(SSO-Security-Adapter, TrustToken)
    Note over OM: Responsibilities, Positionen,<br/>Sichtbarkeit auf Datensatzebene
    OM-->>AI: nur die für die Person sichtbaren Daten
    AI-->>M: 200 + Daten
    end

    M-->>E: Tool-Ergebnis
    E-->>C: Tool-Ergebnis

    Note over C,K: Token abgelaufen: Client holt per Refresh ein neues JWT,<br/>mcp-siebel tauscht beim nächsten Aufruf neu.<br/>Session in Keycloak beendet: Introspection liefert active=false,<br/>Siebel antwortet 401, kein Fallback auf ein anderes Konto.
```