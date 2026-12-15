# Roadmap

A living planning document for mcp-siebel. It is **not a commitment**: the
project is a work in progress and ships breaking changes without notice (see
the README disclaimer). Use it to coordinate direction; track what actually
landed in [`CHANGELOG.md`](CHANGELOG.md).

Legend for the matrix: **✓** shipped · **●** slotted for that release · **○**
partial work lands there · **–** not planned · blank = not yet slotted.

## Open decisions in this draft

These were proposed in the review and are applied below as defaults. Each can
be reverted.

1. **Sign-in happens at the edge.** The server does not run its own Keycloak
   PKCE browser flow. It consumes the identity or token the OAuth edge
   forwards. (Alternative: keep a server-side PKCE flow for deployments
   without an edge.)
2. **Identity work stays in 0.2.3 and absorbs the auth hook.** 0.2.3 ships
   OAuth2 and the responsibility lookup, nothing else. The auth hook and the
   trusted-upstream item planned for 0.5.0 become part of it, so the former
   0.5.0 identity release is dropped and MCP surface moves from 0.6.0 to
   0.5.0. CLI and publishing stay 0.3.0, extensibility stays 0.4.0.
3. **stdio stays a dev/test transport** using the Siebel SSO header.
   Production use goes through the HTTP transport behind the edge.
4. **Service-account access is a future, unslotted item.** No such mode
   exists in the code today.
5. **Authentication is set in a JSON config file.** It selects one of two
   modes: Siebel SSO header (`dev` only) or OAuth2 (`dev` and `prod`). The
   server refuses to start when the file asks for an unsafe combination.
   (Alternative: environment variables only.)
6. **Review findings are split by where the code changes.** The write-retry
   and log-redaction fixes touch the Siebel client that OAuth2 rewrites, so
   they ship with 0.2.3. The SSE session-id fix and the unused
   `max_queue_depth` setting go to 0.3.0.

## Deployment model

mcp-siebel is meant to run behind an OAuth-enabled edge and is never exposed
directly. Typical edges:

- Keycloak with a reverse proxy, nginx with oauth2-proxy, or IIS with Apache
- LiteLLM or a custom gateway that handles user authentication and
  authorization

The edge authenticates the person. Siebel then decides what that person may
do and see, through responsibilities, positions and row-level visibility on
every REST call. mcp-siebel sits between them and must carry the edge's
verified identity through to Siebel unchanged.

What the edge must forward depends on the Siebel-side mode:

- **OAuth2 mode** needs the person's **access token** (in the
  `Authorization` header or a configured forwarding header). mcp-siebel
  verifies it itself (issuer, signature, expiry, audience, scope) even
  behind the edge, and uses it to obtain the Siebel token. An identity
  header without a token is not enough.
- **SSO header mode** needs only a username. It is accepted from the
  `authenticate` tool or from a configured edge header, and only in `dev`.

The edge must make sure the client reaches mcp-siebel only through it, and
must remove client-supplied copies of any forwarding header it sets. If the
edge passes MCP discovery through to the server, mcp-siebel can publish its
OAuth protected-resource metadata; an edge that handles MCP authorization
itself turns this off.

## Siebel-side authentication

How mcp-siebel authenticates to the Siebel REST API decides who Siebel
believes is calling.

- **OAuth bearer tokens (recommended for production).** Each downstream call
  carries an access token for the user (a JWT issued by the IdP, for example
  Keycloak). Siebel confirms the token with the IdP through introspection at
  the Application Interface before it runs the request, then applies the
  user's responsibilities, positions and row-level visibility. This is the
  safest option and the one to use in production. Siebel validates tokens by
  introspection only; it requires the Object Manager and its security adapter
  in SSO mode. See Oracle's [Using OAuth with REST Inbound Web
  Services](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.10/szsec/c-Using-OAuth-with-REST-Inbound-Web-Services.html).
  Planned for 0.2.3.
- **Siebel SSO header (evaluation and non-production only).** The server
  sends the username in a trusted header (`SIEBEL_SSO_HEADER`, default
  `SBL_USER`) and Siebel accepts it without checking it with the IdP. Use it
  only for evaluation, development and test environments. Anyone who can
  reach a Siebel endpoint that trusts this header, or the mcp-siebel server
  in this mode, can act as any Siebel user. This is the only mode up to 0.2.2.

## Feature × release matrix

| Feature | 0.2.2 | 0.2.3 | 0.3.0 | 0.4.0 | 0.5.0 | Future |
|---|:--:|:--:|:--:|:--:|:--:|:--:|
| **Tool-set gaps** | | | | | | |
| Attachment download | ✓ | | | | | |
| "Scroll all" cursor helper | ✓ | | | | | |
| Repository discovery (REST-enabled BO/BC) | ✓ | | | | | |
| Employee responsibility names in the caller's Siebel visibility | | ● | | | | |
| Batch / multi-BC tool | | | | | | ● |
| **Identity** | | | | | | |
| JSON auth config (SSO header `dev` / OAuth2 `dev`+`prod`) | | ● | | | | |
| Pluggable inbound identity hook | | ● | | | | |
| Edge-forwarded access token, verified by the server | | ● | | | | |
| Per-user Siebel OAuth token (token exchange or forward) | | ● | | | | |
| Per-user sessions, token lifecycle and isolation | | ● | | | | |
| Streamable HTTP transport for production | | ● | | | | |
| Server-side PKCE sign-in without an edge | | | | | | ○ |
| Service-account access for approved machine workloads | | | | | | ○ |
| **CLI & operability** | | | | | | |
| `--list-tools` | | | ● | | | |
| `--check-config` | | | ● | | | |
| `--validate-spec <file>` | | | ● | | | |
| `/ready` vs `/health` split | | | ● | | | |
| Structured, documented log format | | | ● | | | |
| SSE transport returns a usable session id | | | ● | | | |
| **Publishing** | | | | | | |
| Enable PyPI publishing in the release workflow | | | ● | | | |
| Published container image | | | ● | | | |
| **Extensibility** | | | | | | |
| External tool specs | | | | ● | | |
| Embedding guide (incl. edge and auth setup) | | ○ | | ● | | |
| **MCP surface & observability** | | | | | | |
| MCP `resources` | | | | | ● | |
| MCP `prompts` | | | | | ● | |
| OpenTelemetry tracing | | | | | ● | |
| **Host responsibility (out of scope)** | | | | | | |
| Redis `SessionStore` | | | | | | – |
| Per-key scopes and rate limits | | | | | | – |
| Multi-tenancy | | | | | | – |

## 0.2.2 — Tool-set gaps

**Shipped in 0.2.2** — see [`CHANGELOG.md`](CHANGELOG.md).

**Theme:** close the most visible gaps in the bundled tool set.

- **Attachment download** — a counterpart to the existing `upload_attachment`
  (currently disabled). It follows the same fail-closed `enabled` convention.
  It needs a size cap and a decision on returning content versus a reference.
- **"Scroll all" cursor helper** — pagination over `query_data` with an upper
  bound on the number of records fetched.
- **Repository discovery (REST-enabled BO/BC)** — builds on
  `list_business_objects` and `describe_repository`, so clients can find what
  is actually exposed.

## 0.2.3 — Personal sign-in (OAuth2) and employee responsibilities

**Required outcome.** Every eligible Siebel user signs in through the
organization's OAuth edge and uses mcp-siebel with their own Siebel identity.
Siebel enforces that user's record visibility and permissions on every
downstream call. New users are onboarded through the organization's identity
management, without code changes, a per-user client registration or a user
list in the server.

- **Auth config file.** A JSON file (path in `SIEBEL_AUTH_CONFIG`, with a
  bundled JSON Schema) selects the environment (`dev` or `prod`) and the
  Siebel-side mode (`sso_header` or `oauth2`) and holds the OAuth2 settings.
  Secrets are referenced by environment-variable name, never stored in the
  file. The file is read once at startup and not hot-reloaded. The server
  refuses to start on an unsafe combination: `sso_header` in `prod`, OAuth2
  without HTTPS or TLS verification, demo mode with OAuth2, or the stdio
  transport with OAuth2. Without the file, the server keeps the 0.2.2
  behaviour (`sso_header`, treated as `dev`) and logs a warning.
- **Inbound identity hook.** One narrow interface resolves the caller of
  each request or rejects it. Built-in resolvers: verified access token
  (OAuth2), and username from `authenticate` or a configured edge header
  (SSO header mode, `dev` only). A host can plug in its own resolver. This
  replaces the separate auth hook and gateway items planned earlier for a
  later release.
- **Verified access token.** In OAuth2 mode every protected request carries
  the user's access token, forwarded by the edge. The server checks issuer,
  signature, expiry, audience and required scope, rejects ID tokens, and
  identifies the caller by issuer and subject. A shared `MCP_API_TOKEN`
  never identifies a person.
- **Per-user Siebel token.** The server obtains a Siebel access token for
  the same person, by token exchange at the IdP (default) or, if the edge
  already issues a token for Siebel, by forwarding it after checking its
  audience. No fallback to the SSO header, a shared account or a technical
  user.
- **Per-user sessions.** Production uses the Streamable HTTP transport.
  Sessions are bound to the verified caller; a session id alone grants
  nothing. Siebel tokens and visibility-dependent caches are kept per
  session. Re-authentication as another person starts a new session. The
  legacy SSE and REST routes are not served in OAuth2 mode.
- **Responsibility lookup.** An operator-enabled, read-only tool for the
  signed-in user's visible responsibility assignments, derived from the
  verified identity, with the Employee and Responsibility mapping, view mode
  and pagination verified against the target installation. Responsibility
  names describe assignments; they are not a substitute for Siebel
  authorization.
- **Siebel client fixes from the review.** The OAuth2 work rewrites the
  Siebel client's authentication, so two fixes ship with it: no automatic
  retry of write requests after a 401 (only one GET retry, after a fresh
  token), and Siebel error bodies are truncated and redacted in the logs.
- **SSO header mode documented as non-production.** README,
  `docs/mcp-clients.md` and the system prompt state that `authenticate`
  trusts the username it is given, that the password is not checked against
  Siebel, and that this mode is for evaluation, development and test only.
- **Release acceptance.** Two ordinary users with different visibility run
  the same read through the edge, concurrently; results match their own
  Siebel reference sessions and Siebel confirms both effective logins.
  Verify denied access, session isolation, token expiry and renewal, logout,
  onboarding of a further user without a code change, and that bypass paths
  fail: a direct SSO header to the OAuth-configured Siebel endpoint, a
  request to mcp-siebel without a valid token, and a token issued for a
  different audience. Report target-system acceptance separately from
  automated tests.
- **Dependencies.** An edge that forwards the user's access token; Keycloak
  with Standard Token Exchange (or an edge that issues a Siebel-audience
  token); a unique mapping from each Keycloak account to its existing Siebel
  login; Siebel REST Inbound configured for OAuth with the Object Manager and
  security adapter in SSO mode. Unmapped or locked accounts get no substitute
  user.

Oracle introduced [Siebel AI
Connectors](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.8/szsig/siebel-ai-connectors.html)
in Siebel CRM [26.7](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.7/szwhn/wn-26-7.html).
They publish selected Siebel Open Integration REST operations as MCP tools.
This project targets the classic Siebel REST endpoint directly and offers
stdio access for development and composed tools such as the responsibility
lookup.

## 0.3.0 — CLI, operability & publishing

**Theme:** make the server easy to check, run and install.

- **`mcp-siebel --list-tools`** — prints the resolved tool set with kind and
  enabled state.
- **`mcp-siebel --check-config`** — validates env, the auth config file and
  the tool spec without starting a server. It exits non-zero on failure so
  it works in CI.
- **`mcp-siebel --validate-spec <file>`** — validates an external spec against
  the schema, which fits the `feat/external-tool-specs` work.
- **`/ready` vs `/health` split** — `/health` means the process is up;
  `/ready` means Siebel and, in OAuth2 mode, the IdP are reachable.
- **Structured logs** — the existing correlation id plus a documented log
  format, so a host can ingest them.
- **Enable PyPI publishing in the release workflow** — the workflow already
  cuts a GitHub Release on a `v*` tag; the deferred PyPI step is turned back
  on, replacing the git-install instructions.
- **Published container image** — an image for the HTTP transport,
  stateless and single-replica by default.
- **SSE session id** — over the legacy HTTP/SSE transport the session tool's
  result carries only its text, and the tool schemas lack a `session_id`
  property, so follow-up tools cannot be used in SSO header mode. Return the
  id and inject the property as the stdio transport does.
- **Housekeeping** — remove or wire up the unused `max_queue_depth` setting.

## 0.4.0 — Extensibility

**Theme:** let a host project adapt mcp-siebel to its own needs without forking
or patching it.

- **External tool specs** — a host supplies its own tool-spec file that is
  layered over the bundled one: it can add tools, override descriptions and
  schemas, and switch tools on or off via `enabled`. The bundled spec stays
  untouched, and the existing validation, fail-closed `enabled` and
  hot-reload rules apply to the combined result. A layered spec cannot
  weaken the session tool's contract in OAuth2 mode.
- **Embedding guide** — documentation for integrating the server into another
  project, covering both ways of running it (mounted in a host app, or as a
  separate sidecar process). It lists which environment variables, config
  and spec files the host owns, and what the server guarantees. 0.2.3 ships
  the edge and auth part of it.

## 0.5.0 — MCP surface & observability

**Theme:** expose more of what the server knows to MCP clients, and make it
observable. Both are additive and optional.

- **MCP `resources`** — expose repository metadata (business objects,
  components, fields) as MCP resources, so clients can read it directly
  instead of calling a tool.
- **MCP `prompts`** — publish reusable prompt templates, starting with the
  bundled Siebel system prompt.
- **OpenTelemetry tracing** — spans for tool calls and Siebel requests, tied
  to the existing correlation id. It ships as an optional extra and is imported
  lazily, so a base install pulls no tracing dependencies. The packaging test
  is extended to cover it.

## Future / on request

- **Batch / multi-BC tool** — query or update several business components in
  one call.
- **Server-side PKCE sign-in** — for deployments without an OAuth edge; the
  server would act as an OAuth client toward Keycloak itself.
- **Service-account access** — a separate deployment profile for explicitly
  approved machine workloads (OAuth client credentials), labelled as a
  technical identity and never a fallback for a personal session.

## Out of scope (host responsibility)

These belong to the architecture around the server. They are only revisited if
a host project shows it cannot handle them itself.

- **Redis `SessionStore`** — shared session state for multiple replicas.
- **Per-key scopes and rate limits** — better enforced at the gateway or
  reverse proxy.
- **Multi-tenancy** — one process serving several Siebel backends. Run one
  instance per Siebel instead.
