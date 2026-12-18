# Integrating mcp-siebel with your Keycloak

This guide is for a customer's IT and identity team. It lists every object
that must exist in Keycloak (or another OIDC identity provider) so that
mcp-siebel can verify users' tokens, exchange them for Siebel tokens, and let
people work through MCP clients (ChatGPT, Claude Desktop, `mcp-remote`, the
reference browser chat of the 0.3.0 harness, or a host application such as
UnifiedCRM).

**The short answer to "what is the Siebel MCP server called in Keycloak":**
the server's own Keycloak client is the confidential client configured as
`auth.oauth2.downstream.client_id` — `mcp-siebel` in
[`config.prod.example.json`](../config.prod.example.json). It is the client
that requests the token exchange. It is not the only object a deployment
needs, and **every ID in this guide is an example**: each one is
configurable, and what matters is only that the Keycloak object and the
mcp-siebel configuration key agree (see
[docs/configuration.md](configuration.md)).

The end-to-end flow — discovery, sign-in, local token verification,
exchange, Siebel call with introspection — is drawn in
[docs/oauth2_token_exchange.md](oauth2_token_exchange.md).

All names, domains and secrets in this guide are placeholders. Nothing here
is customer data.

## 1. What gets created and why

| # | Keycloak object | Example ID | Purpose | Recommended settings |
|---|---|---|---|---|
| K1 | Confidential client of the MCP server | `mcp-siebel` | The server's own identity: the requesting client of the token exchange; must also appear in `aud` of inbound tokens | Client authentication on (secret or signed JWT); standard flow, implicit, direct access grants and service accounts **off**; **standard token exchange on**; refresh tokens from the exchange off; consent off. Default scopes: `basic`, the login claim (K7), the Siebel scopes (K8) and an *audience scope* that adds K3 and K4 to the exchanged token (see "Behaviours verified on Keycloak 26.8") |
| K2 | Client scope for the MCP resource | `mcp:siebel` | Puts mcp-siebel's audience into user tokens | Two audience mappers: *Included Custom Audience* = the MCP URL (`https://mcp.<domain>/mcp`), *Included Client Audience* = K1. Default scope on K5 and K6 |
| K3 | Siebel target client | `siebel-rest` | The audience of the exchanged Siebel token | No login flows; used only as the `audience` of the exchange |
| K4 | Introspection client for Siebel | `siebel-introspect` | Siebel AI (Application Interface) introspects every token with it | Confidential; no login flows; the **introspection compatibility switch on** (Keycloak 26.6.2 and later, see below); the credentials go into the Siebel Application Interface configuration (Siebel team) |
| K5 | User-facing client of the harness / host app | `harness` | The browser chat (or host application) signs users in with it | Confidential; standard flow with **PKCE S256 required**; exact redirect URI; post-logout redirect; web origins exact; direct access grants off; default scopes include K2 and K7 |
| K6 | User-facing client(s) for external MCP clients | e.g. `mcp-chatgpt`, `mcp-desktop` | ChatGPT connector, Claude Desktop / `mcp-remote` | Per client: public with PKCE, or confidential (ChatGPT uses a confidential client with `client_secret_basic`); exact redirect URIs as supplied by the client product; default scopes include K2 and K7 |
| K7 | Siebel login claim | user attribute `siebel_user` → claim `siebel_user` | Carries the Siebel login into the tokens | Mapper on a client scope (default on K1, K5, K6); the attribute comes from the directory (LDAP/AD federation) or is maintained in Keycloak; mind upper/lower case — Keycloak stores usernames lower-case, Siebel logins are often upper-case |
| K8 | Siebel scopes | `data`, `service`, `workspace` | Scopes Siebel REST expects in the token (one per first path segment the tools call) | Default client scopes where the Siebel token is minted: with `token_exchange` on K1 (the exchanged token gets the requester's default scopes, filtered by `audience`) **and also on the sign-in clients K5/K6** (the server refuses an exchange that would add scope); with `forward` on K5/K6. `workspace` only if `describe_repository` is used |
| K9 | Roles for the harness | `siebel-reader`, `siebel-writer`, `harness-admin` | Tool permissions and the admin view in the harness | Realm roles (the example realm; claim `realm_access.roles`) or client roles on K5 (claim `resource_access.<client>.roles`), mapped to directory groups; the role claim must be in the **access token** — the harness reads the claim named by `oidc.role_claim` (section 4c) |
| K10 | Users | existing directory users | — | Nothing to create: no local users in a customer realm |

Two behaviours to be aware of before you start:

- **Token-exchange scope behaviour (K8) depends on the Keycloak version.**
  Do not rely on this table alone — section 5 has a verification step (decode
  the exchanged token and check `aud`, `scope`, `siebel_user`) that is
  mandatory for every deployment.
- **Keycloak older than 26.2, or token exchange not allowed by policy:**
  use `downstream.strategy: forward` instead (K8 then applies to K5/K6, and
  the `siebel-rest` audience is added to user tokens). Record that the
  forwarded token is then also valid directly at Siebel REST — the weaker
  audience separation described in [docs/configuration.md](configuration.md).

### Behaviours verified on Keycloak 26.8

These were found by running the complete flow against Keycloak 26.8.3 (the
version of the example stack) and fixing each failure in turn. They are the
points where a hand-built or imported setup most often goes wrong:

1. **`sub` must exist.** The `basic` client scope mints `sub`. A normal realm
   has it as a default scope; a realm built from a partial import or from
   scratch may not. Without `sub` the server refuses every token.
2. **K1's audience scope.** With standard token exchange (v2) the audience of
   the exchanged token is taken from the *requester's* default scopes, not
   from the request alone. K1 therefore needs a dedicated client scope
   (example: `siebel-rest-audience`) with *Included Client Audience* mappers
   for K3 — and K4, see point 4 — as a default scope. The `audience`
   parameter of the exchange then only selects among them.
3. **Siebel scopes on the sign-in clients too.** The server checks that the
   exchanged token does not carry more scope than the token it came from. If
   `data` and `service` are default scopes on K1 only, the user token lacks
   them and the exchange is refused. Make them default scopes on K5/K6 as
   well.
4. **The introspection switch (K4).** Since Keycloak 26.6.2 a client may
   introspect only tokens that have it in their audience. Siebel's
   introspection client K4 is not the audience of anything, so it would
   always see `active: false`. Turn on the client attribute
   *allow token introspection without audience check*
   (`allow.token.introspection.without.audience.check` — a documented
   compatibility switch for exactly this case) on K4. Adding K4 to the
   exchanged token's audience is the alternative, but with the v2 exchange
   only the requested audience is honoured, so the switch is the way.

Treat the list as a checklist, not as a replacement for section 5: another
Keycloak version may behave differently.

## 2. Where to create it

**Recommended: in your existing realm** — the one that already federates the
Siebel users. The users, their MFA and their deprovisioning stay exactly as
they are; only clients, scopes, mappers and roles are added. A separate
realm only makes sense if your policy requires it, and then the user
federation must be set up there as well.

**Naming:** you may use your own convention (for example
`<env>-mcp-siebel` instead of `mcp-siebel`). PaW then sets the matching
configuration values (`auth.oauth2.downstream.client_id`,
`auth.oauth2.inbound.required_scopes`, and the audience names) — as long as
the Keycloak object and the configuration agree, the names do not matter.

## 3. Information exchange

### What PaW provides to you

- The public hostnames: `mcp.<domain>`, and `chat.<domain>` if the reference
  browser chat is used.
- The redirect and post-logout URIs of the clients (K5, K6).
- The MCP audience URL: `https://mcp.<domain>/mcp`.
- The required scope name (`mcp:siebel`) — or the name agreed instead.
- The list of objects K1–K9 with recommended settings (section 1 above).
- The partial-import file for section 4 (clients, client scopes, mappers,
  client roles; no users, no secrets, placeholders for hostnames) for you to
  review and edit before importing.

### What we need from you

- The issuer URL: `https://<host>/realms/<realm>`.
- The client IDs you chose for K1 and K5.
- The **client secrets** for K1 and K5 — via a secure channel, never by
  e-mail and never in the repository. mcp-siebel reads its secret from the
  environment variable named by `auth.oauth2.downstream.client_secret_env`.
- The CA chain of your IdP if it is not publicly trusted.
- The claim that carries the Siebel login (`siebel_user` by convention, or
  the name of your claim) and its case rules.
- The group→role mapping for K9 (which directory groups get
  `siebel-reader`, `siebel-writer`, `harness-admin`).
- Two or three test accounts with different Siebel visibility (A, B, C), and
  the Siebel team's contact for the introspection credentials (K4).

## 4. Step by step

Both paths create the objects of section 1. Use whichever fits your change
process; verify with section 5 either way.

### (a) Admin console

1. **K1 — client `mcp-siebel`** (or your name): create a confidential client.
   Client authentication **on** (client secret or signed JWT). Standard
   flow, implicit, direct access grants and service accounts **off**.
   In *Advanced*: **standard token exchange on**, refresh tokens from the
   exchange off. Consent off.
2. **K2 — client scope `mcp:siebel`**: create the scope with two audience
   mappers: *Included Custom Audience* = `https://mcp.<domain>/mcp`,
   *Included Client Audience* = the K1 client. Where your Keycloak supports
   it, the resource-indicators feature (RFC 8707) is an alternative to the
   custom-audience mapper.
3. **K3 — client `siebel-rest`**: create the client and leave every login
   flow off; it is only the audience of the exchange.
4. **K4 — client `siebel-introspect`**: confidential, no login flows. Hand
   its credentials to the Siebel team for the Application Interface.
5. **K5 — client `harness`** (only if the browser chat is used):
   confidential, standard flow, **PKCE S256 required**, exact redirect URI
   `https://chat.<domain>/auth/callback`, post-logout redirect
   `https://chat.<domain>/`, web origins exact, direct access grants off.
   Add K2 and K7 as default scopes.
6. **K6 — external MCP clients**: one client per product, with the exact
   redirect URIs the product supplies (ChatGPT: confidential with
   `client_secret_basic`; Claude Desktop / `mcp-remote`: public with PKCE).
   Add K2 and K7 as default scopes.
7. **K7 — login claim**: a client scope with a *user attribute* mapper:
   attribute `siebel_user` → claim `siebel_user`. Make it a default scope on
   K1, K5 and K6. Maintain the attribute through your directory federation
   or in Keycloak. Check the case: the value must be the exact Siebel
   login, upper case where Siebel expects it.
8. **K8 — Siebel scopes**: make `data` and `service` (and `workspace` only
   if `describe_repository` is enabled) default client scopes where the
   Siebel token is minted — on K1 for the exchange strategy, on K5/K6 for
   the forward strategy.
9. **K9 — roles**: client roles `siebel-reader`, `siebel-writer`,
   `harness-admin` as realm roles (or client roles on K5), mapped to your
   directory groups, with the role claim in the **access token** (the
   `roles` client scope does this for realm roles). Only users who have one
   of the mapped roles can use the harness chat at all.
10. **Basics that an imported realm may lack**: the `basic` scope (for
    `sub`) as a default scope on K1, K5 and K6; K1's audience scope (point 2
    above); `data` and `service` on K1 **and** K5/K6; the introspection
    switch on K4.

### (b) Partial import

Import `harness/deploy/keycloak/customer-partial-import.example.json`
(ships with the 0.3.0 harness stack) through *Realm settings → Partial
import*. It contains the clients, client scopes, mappers and client roles of
K1–K9 with placeholder hostnames, **no users and no secrets**. Review and
edit it before importing — it is an example, not a turnkey configuration.
(The example realm of the local stack is generated from the same
definitions, so the two files cannot drift apart.)

### (c) Harness settings that must agree with the realm

Only if the browser chat is used. The harness reads these from its
configuration (`harness.config.json`, see
[docs/configuration.md](configuration.md) for the server side and
`harness/deploy/harness.config.example.json` for the harness); in the
container stack they come from `.env` (`IDP_*`) — see
[`docs/harness/deploy-poc.md`](harness/deploy-poc.md).

| Harness key | Stack variable | Must equal |
|---|---|---|
| `oidc.issuer` | `IDP_ISSUER` | the `iss` of your tokens, exactly (`https://<host>/realms/<realm>`) |
| `oidc.client_id` | `IDP_HARNESS_CLIENT_ID` | K5 |
| `oidc.role_claim` | `IDP_ROLE_CLAIM` | the path of the role claim in the access token (`realm_access.roles`, or `resource_access.<client>.roles`) |
| `oidc.login_claim` | `IDP_LOGIN_CLAIM` | K7 — the claim that carries the Siebel login |
| `guardrails.roles` | (config file) | the role names you created for K9: the key is the role, the value the tool classes it may use (`read_only`, `write`, `destructive`, or tool names) |
| `guardrails.admin_role` | (config file) | the role that may open the audit view (default `harness-admin`) |

A signed-in person with none of the roles named in `guardrails.roles` gets a
clear "no role" message and no Siebel tools — the guardrail fails closed. If
your directory groups map to other role names, change the keys of
`guardrails.roles` (and `admin_role`); do not rename the roles in the realm
to fit the example. The mcp-siebel side (`auth.oauth2.*`) uses the same
issuer, K1, K3 and K7 values — the stack renders its configuration from the
same `.env`.

## 5. Verification

Every deployment runs these checks. Decode tokens with any JWT decoder
(e.g. `jq -R 'split(".")[1] | @base64d | fromjson'`).

**Scripted:** `harness/eval/idp_verify.py` performs steps 1–4 below against
any IdP and prints what it checked, with a hint for each failure. It needs a
user access token (captured through the harness or `mcp-remote` — the only
way when the realm requires MFA) and the K1 and K4 secrets in the
environment, never on the command line:

```bash
IDP_ISSUER=https://<idp-host>/realms/<realm> \
IDP_MCP_CLIENT_ID=<K1> IDP_INTROSPECT_CLIENT_ID=<K4> IDP_SIEBEL_AUDIENCE=<K3> \
MCP_AUDIENCE=https://mcp.<domain>/mcp \
MCP_SIEBEL_CLIENT_SECRET=... SIEBEL_INTROSPECT_SECRET=... \
uv run python harness/eval/idp_verify.py --access-token "$TOKEN"
```

(`--ca` names the CA bundle when your IdP's certificate is not publicly
trusted; `--skip-mcp` stops after step 3 when the MCP server is not running
yet.) On the example realm, `--login cable` signs in by itself. The script
was validated against the example Keycloak 26.8.3 run *outside* the
`customer-idp` profile, as if it were yours (see
[`docs/harness/deploy-poc.md`](harness/deploy-poc.md)); it fails, with the
matching hint, on a wrong K4 secret and on a wrong claim name. The manual
steps follow.

1. **User token**: sign in through the harness or `mcp-remote` and capture
   the access token. Decode it: `aud` contains the MCP URL
   (`https://mcp.<domain>/mcp`) **and** the K1 client; `scope` contains
   `mcp:siebel`; `siebel_user` is present with the exact Siebel login.
2. **Token exchange** — as the K1 client:

   ```bash
   curl -s https://<idp-host>/realms/<realm>/protocol/openid-connect/token \
     -u '<K1 client id>:<K1 client secret>' \
     -d grant_type=urn:ietf:params:oauth:grant-type:token-exchange \
     -d subject_token='<the user access token>' \
     -d audience='siebel-rest'
   ```

   Decode the result: `aud` = `siebel-rest`, the same `sub` as the input
   token, the expected Siebel scopes (`data`, `service`), `siebel_user`
   present. If the scopes are missing, see K8 in section 7.
3. **Introspection** — as the K4 client:

   ```bash
   curl -s https://<idp-host>/realms/<realm>/protocol/openid-connect/token/introspect \
     -u '<K4 client id>:<K4 client secret>' \
     -d token='<the exchanged token>'
   ```

   Expect `"active": true` (and `siebel_user` in the response).
4. **End to end**: start mcp-siebel with the configuration
   ([`config.prod.example.json`](../config.prod.example.json) as the
   template) and call `get_signed_in_user` as a test user through an MCP
   client. The answer must be that user's Siebel login.

## 6. Security notes

- **Exact redirect URIs** on every user-facing client — no wildcards, and
  exact web origins only.
- **PKCE required** on every client that a browser or desktop tool drives
  through the standard flow.
- **No direct access grants** on user-facing clients (K5, K6) — no
  password flow at the client.
- **Consent off** only for first-party clients; anything third-party keeps
  consent on.
- **Secret rotation**: the K1 and K4 secrets are long-lived credentials —
  plan their rotation (mcp-siebel takes its secret from the environment, so
  rotation is a deployment change, not a code change).
- **Token lifetimes**: keep access tokens short; refresh happens in the
  host application / BFF, never in the browser.
- **`EnableAnonAccess=false`** on the Siebel REST profile used by
  mcp-siebel, so a misrouted or header-stripped request fails closed
  instead of running as an anonymous user.

## 7. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| mcp-siebel returns 401 *invalid audience* | K2 is not a default scope on the client the user signed in with, or the audience URL in K2 differs from `auth.oauth2.inbound.audience` | Add K2 as a default scope on K5/K6; align the URLs |
| Token exchange fails with `invalid_client` | K1 client authentication is off, or the secret in `SIEBEL_OAUTH_CLIENT_SECRET` is wrong | Client authentication on; correct secret |
| Token exchange fails with `access_denied` | Standard token exchange not enabled on K1, or K1 is missing from the inbound token's `aud` | Exchange switch on; K2's *Included Client Audience* must be K1 |
| Siebel returns 401 | K8 scopes missing in the exchanged token, the K7 claim missing or in the wrong case, or wrong K4 credentials at the Application Interface | Decode the token (section 5); check the mapper and the introspection credentials |
| `get_signed_in_user` shows a lower-case login | Keycloak lower-cases usernames; Siebel expects the original case | Maintain the exact Siebel login in the `siebel_user` attribute and use the claim, not `preferred_username` |
| mcp-siebel rejects every token (no `sub`) | The `basic` client scope is not a default scope of the signing-in client | Add `basic` as a default scope (K1, K5, K6) |
| The exchange succeeds but `aud` of the result is not K3, or the Siebel call fails on audience | K1 has no audience scope for K3 (v2 takes the audience from the requester's default scopes) | Add the audience scope with *Included Client Audience* = K3 as a default scope of K1 |
| The exchange is refused although K1 is correct, with a message about scope | `data`/`service` are default scopes on K1 but not on the sign-in client — the exchanged token would have more scope | Make the Siebel scopes default scopes on K5/K6 as well |
| Introspection at K4 returns `active: false` for a token that is fine | Keycloak 26.6.2 and later introspect only for clients in the token's audience | Turn on the introspection compatibility switch on K4 (section 1, point 4) |
| The harness shows "no role" after sign-in | The role claim is missing from the access token, `oidc.role_claim` points elsewhere, or no role in `guardrails.roles` matches | Decode the **access** token; set `role_claim` to the real path; align the role names (section 4c) |
| Sign-in in the harness fails with `invalid_scope` | The harness requests `openid profile mcp:siebel`; K5 lacks one of them as a (default or optional) scope | Give K5 the `profile` and `mcp:siebel` scopes |
| The stack's `idp-check` fails with a certificate error | The IdP's certificate is signed by a CA the containers do not trust | Append the IdP's CA chain to the bundle file named by `CA_BUNDLE_FILE` (see `docs/harness/deploy-poc.md`) |
| The stack's `idp-check` says the issuer differs | The IdP's discovery document names another issuer than `IDP_ISSUER` (often a hostname or proxy-header difference) | Set `IDP_ISSUER` to the discovery document's `issuer`, and fix the IdP's hostname/proxy settings so browsers and containers see the same one |
