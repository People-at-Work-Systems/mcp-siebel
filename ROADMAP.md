# Roadmap

A living planning document for mcp-siebel. It is **not a commitment**: the
project is a work in progress and ships breaking changes without notice (see
the README disclaimer). Use it to coordinate direction; track what actually
landed in [`CHANGELOG.md`](CHANGELOG.md).

Legend for the matrix: **✓** shipped · **●** slotted for that release · **○**
partial work lands there · **–** not planned · blank = not yet slotted.

## Open decisions in this draft

These were proposed in the reviews and are applied below as defaults. Each can
be reverted.

1. **Sign-in happens at the edge.** The server does not run its own Keycloak
   PKCE browser flow, login page, redirect or callback. It consumes the token
   the OAuth edge forwards and verifies it. (Alternative: a server-side PKCE
   flow for deployments without an edge.)
2. **Identity work stays in 0.2.3 and absorbs the auth hook.** The auth hook
   and the trusted-upstream item planned earlier for a later release become
   part of 0.2.3.
3. **The `authenticate` tool is removed in 0.2.3.** It asked the model to pass
   a user's username and password as tool arguments, in clear text. The
   server never handles credentials: a session is created by the transport
   for the verified caller (OAuth2) or for the configured development user
   (SSO header mode). Handling credentials is a job for a host or the
   harness. A host-side sign-in that is consistent with the OAuth2 path is
   rebuilt with the harness in 0.3.0 (shipped).
4. **stdio stays a dev/test transport** using the Siebel SSO header and the
   development user from the configuration. Production use goes through the
   HTTP transport behind the edge.
5. **One consolidated JSON configuration file** holds every setting,
   including the authentication section. Secrets stay in environment
   variables. Tool definitions, including a tool's Siebel mapping, stay in
   the tool spec.
6. **A lightweight harness ships in 0.3.0**, in the same repository but
   strictly separate from the MCP server: a browser chat interface and
   gateway functions such as extended guardrails. The server keeps only
   simple guardrails. CLI and publishing move to 0.4.0, extensibility to
   0.5.0, MCP surface stays 0.6.0.
7. **Fixes from the first customer test ship in 0.2.3.** They came out of the
   live acceptance runs against Siebel 26.x and are needed for a usable
   0.2.3: tool annotations, `describe_repository` on 26.x, `calculate_date`
   periods, `sort_spec` normalisation, actionable error texts and a private
   `/health`.
8. **Service-account access is a future, unslotted item.** No such mode
   exists in the code.

## Deployment model

mcp-siebel is meant to run behind an OAuth-enabled edge and is never exposed
directly. Typical edges:

- Keycloak with a reverse proxy, nginx with oauth2-proxy, or IIS with Apache
- LiteLLM or a custom gateway that handles user authentication and
  authorization
- a host application, such as the harness shipped in 0.3.0, that signs its
  users in and calls mcp-siebel on their behalf

The edge authenticates the person. Siebel then decides what that person may
do and see, through responsibilities, positions and row-level visibility on
every REST call. mcp-siebel sits between them and must carry the edge's
verified identity through to Siebel unchanged.

In OAuth2 mode the edge forwards the person's **access token** (in the
`Authorization` header or a configured forwarding header). mcp-siebel verifies
it itself (issuer, signature, expiry, audience, scope) even behind the edge,
and uses it to obtain the Siebel token. An identity header without a token is
never accepted.

The edge must make sure the client reaches mcp-siebel only through it, and
must remove client-supplied copies of any forwarding header it sets. If the
edge passes MCP discovery through to the server, mcp-siebel publishes its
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
  in SSO mode, and `EnableAnonAccess=false` on the REST profile so a request
  without a token fails instead of running as the anonymous user. See
  Oracle's [Using OAuth with REST Inbound Web
  Services](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.10/szsec/c-Using-OAuth-with-REST-Inbound-Web-Services.html).
  Shipped in 0.2.3.
- **Siebel SSO header (development and test only).** The server sends the
  configured development user in a trusted header (default `SBL_USER`), and
  Siebel accepts it without checking it with the IdP. Anyone who can reach a
  Siebel endpoint that trusts this header can act as any Siebel user. The
  server refuses this mode outside the `dev` environment.

## Feature × release matrix

| Feature | 0.2.2 | 0.2.3 | 0.3.0 | 0.4.0 | 0.5.0 | 0.6.0 | Future |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Tool-set gaps** | | | | | | | |
| Attachment download | ✓ | | | | | | |
| "Scroll all" cursor helper | ✓ | | | | | | |
| Repository discovery (REST-enabled BO/BC) | ✓ | | | | | | |
| Employee responsibility names in the caller's Siebel visibility | | ✓ | | | | | |
| Signed-in user lookup (`get_signed_in_user`) | | ✓ | | | | | |
| Batch / multi-BC tool | | | | | | | ● |
| **Identity** | | | | | | | |
| Consolidated JSON configuration file (incl. auth section) | | ✓ | | | | | |
| Pluggable inbound identity hook | | ✓ | | | | | |
| Edge-forwarded access token, verified by the server | | ✓ | | | | | |
| Per-user Siebel OAuth token (token exchange or forward) | | ✓ | | | | | |
| Sessions created by the transport; `authenticate` tool removed | | ✓ | | | | | |
| Streamable HTTP transport for production | | ✓ | | | | | |
| Host-side sign-in consistent with OAuth2 | | | ✓ | | | | |
| Server-side PKCE sign-in without an edge | | | | | | | ○ |
| Service-account access for approved machine workloads | | | | | | | ○ |
| **Guardrails** | | | | | | | |
| Simple guardrails in the server (Siebel-only scope, read-only notice) | | ✓ | | | | | |
| Extended guardrails in the harness | | | ✓ | | | | |
| **Customer-test fixes** | | | | | | | |
| MCP tool annotations (`readOnlyHint`, `destructiveHint`) | | ✓ | | | | | |
| `describe_repository` on Siebel 26.x | | ✓ | | | | | |
| `calculate_date` weeks, months, quarters, years, ranges | | ✓ | | | | | |
| `sort_spec` normalisation; actionable Siebel error texts | | ✓ | | | | | |
| Private `/health` detail; configurable bind address and port | | ✓ | | | | | |
| **Harness** | | | | | | | |
| Browser chat interface, separate from the server | | | ✓ | | | | |
| Gateway functions (sign-in, per-user MCP connection) | | | ✓ | | | | |
| **CLI & operability** | | | | | | | |
| `--list-tools` | | | | ● | | | |
| `--check-config` | | | | ● | | | |
| `--validate-spec <file>` | | | | ● | | | |
| `/ready` vs `/health` split | | | | ● | | | |
| Structured, documented log format | | | | ● | | | |
| **Publishing** | | | | | | | |
| Enable PyPI publishing in the release workflow | | | | ● | | | |
| Published container image | | | | ● | | | |
| **Extensibility** | | | | | | | |
| External tool specs (layered) | | | | | ● | | |
| Embedding guide (incl. edge and auth setup) | | ○ | | | ● | | |
| **MCP surface & observability** | | | | | | | |
| MCP `resources` | | | | | | ● | |
| MCP `prompts` | | | | | | ● | |
| OpenTelemetry tracing | | | | | | ● | |
| **Host responsibility (out of scope)** | | | | | | | |
| Redis `SessionStore` | | | | | | | – |
| Per-key scopes and rate limits | | | | | | | – |
| Multi-tenancy | | | | | | | – |

## 0.2.2 — Tool-set gaps

**Shipped in 0.2.2** — see [`CHANGELOG.md`](CHANGELOG.md).

**Theme:** close the most visible gaps in the bundled tool set.

- **Attachment download** — a counterpart to the existing `upload_attachment`
  (currently disabled). It follows the same fail-closed `enabled` convention.
- **"Scroll all" cursor helper** — pagination over `query_data` with an upper
  bound on the number of records fetched.
- **Repository discovery (REST-enabled BO/BC)** — builds on
  `list_business_objects` and `describe_repository`, so clients can find what
  is actually exposed.

## 0.2.3 — Personal sign-in (OAuth2), employee responsibilities, no credential tool

**Shipped in 0.2.3** — see [`CHANGELOG.md`](CHANGELOG.md).

**Required outcome.** Every eligible Siebel user signs in through the
organization's OAuth edge and uses mcp-siebel with their own Siebel identity.
Siebel enforces that user's record visibility and permissions on every
downstream call. New users are onboarded through the organization's identity
management, without code changes, a per-user client registration or a user
list in the server. No tool takes a username, password or token.

- **Consolidated configuration file.** One JSON file (`SIEBEL_CONFIG` or
  `--config`, with a bundled JSON Schema) holds every setting: the flat
  connection, tuning and transport settings, and an `auth` section with the
  environment (`dev` or `prod`), the Siebel-side mode (`sso_header` or
  `oauth2`) and the OAuth2 settings. Command-line flags and environment
  variables override the file. Secrets are never stored in it; the file names
  the environment variable instead. It is read once at startup. The server
  refuses to start on an unknown key, a secret in the file, or an unsafe
  combination: `sso_header` outside `dev`, OAuth2 without HTTPS or TLS
  verification, demo mode with OAuth2, or the stdio transport with OAuth2.
- **Inbound identity hook.** One narrow interface resolves the caller of
  each request or rejects it. Built-in resolvers: the verified access token
  (OAuth2) and the configured development user (`SIEBEL_SSO_DEV_USER`, SSO
  header mode, `dev` only). A host can plug in its own resolver.
- **Verified access token.** In OAuth2 mode every protected request carries
  the user's access token, forwarded by the edge. The server checks issuer,
  signature, expiry, audience and required scope, rejects ID tokens, and
  identifies the caller by issuer and subject. A shared `MCP_API_TOKEN`
  never identifies a person.
- **Per-user Siebel token.** The server obtains a Siebel access token for
  the same person, by token exchange at the IdP or, if the edge already
  issues a token for Siebel, by forwarding it after checking its audience.
  No fallback to the SSO header, a shared account or a technical user.
- **Sessions without a session tool.** The `authenticate` tool and the
  `establishes_session` spec field are removed. The transport creates the
  session for the resolved caller: per MCP session on Streamable HTTP, per
  connection on legacy SSE and stdio, and per caller on the REST routes. No
  tool takes or returns a session id. A session belongs to its caller, a
  session id alone grants nothing, and Siebel tokens and
  visibility-dependent caches are kept per session. The REST routes
  (`/tools`, `/tools/{name}`) keep serving host applications, without
  `/sessions` and without a session id in the request.
- **Signed-in user lookup.** An operator-switchable, read-only tool
  `get_signed_in_user` reports the Siebel login of the current session and
  whether it is a verified person or the development user. The responsibility
  lookup reports the same login with its result.
- **Responsibility lookup.** An operator-enabled, read-only tool for the
  signed-in user's visible responsibility assignments, derived from the
  verified identity. Its Employee and Responsibility mapping, view mode and
  pagination live in the tool spec and are verified against the target
  installation. Responsibility names describe assignments; they are not a
  substitute for Siebel authorization.
- **Simple guardrails.** The server instructions always carry a scope rule:
  the connection is for Siebel CRM tasks only, and other requests are
  declined. When every enabled tool is read-only, they also say that the
  connection cannot create, update or delete records. Both sections are
  added by the server, so a custom system prompt cannot drop them. They steer
  the model; the hard limit is the tool set itself.
- **Customer-test fixes.** From the live acceptance runs: MCP tool
  annotations, `describe_repository` through the Siebel 26.x repository API,
  `calculate_date` periods and ranges, `sort_spec` sent in the form Siebel
  honours, actionable error texts for non-REST Business Objects, invalid
  searchspecs and unknown fields, an unknown Business Object reported as an
  error, a private `/health` detail, and a configurable bind address and
  port.
- **Siebel client fixes from the review.** No automatic retry of write
  requests after a 401 (only one GET retry, after a fresh token), and Siebel
  error bodies are truncated and redacted in the logs.
- **No sign-in logic or test placeholders in the server.** The package has
  no PKCE flow, login, redirect or callback endpoint and no client
  registration. Test helpers (token issuer, JWKS stub, edge stand-in, Siebel
  mock, compose setup) live under `tests/` and `dev/` and are not shipped in
  the wheel.
- **Release acceptance.** Two ordinary users with different visibility run
  the same read through the edge, concurrently; results match their own
  Siebel reference sessions and Siebel confirms both effective logins.
  Verify denied access, session isolation, token expiry and renewal, logout,
  onboarding of a further user without a code change, the scope rule (a
  non-Siebel request is declined), and that bypass paths fail: a direct SSO
  header or a request without a token at the OAuth-configured Siebel
  endpoint, a request to mcp-siebel without a valid token, and a token issued
  for a different audience. Report target-system acceptance separately from
  automated tests.
- **Dependencies.** An edge that forwards the user's access token; Keycloak
  with Standard Token Exchange (or an edge that issues a Siebel-audience
  token); a unique mapping from each Keycloak account to its existing Siebel
  login; Siebel REST Inbound configured for OAuth with the Object Manager and
  security adapter in SSO mode and anonymous access off. Unmapped or locked
  accounts get no substitute user.

Oracle introduced [Siebel AI
Connectors](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.8/szsig/siebel-ai-connectors.html)
in Siebel CRM [26.7](https://docs.oracle.com/en/applications/siebel/siebel-crm/26.7/szwhn/wn-26-7.html).
They publish selected Siebel Open Integration REST operations as MCP tools.
This project targets the classic Siebel REST endpoint directly and offers
stdio access for development and composed tools such as the responsibility
lookup.

## 0.3.0 — Harness (done)

**Theme:** a lightweight harness that people can use in a browser, kept
strictly separate from the MCP server. Shipped in `harness/`; documentation in
[`docs/harness/`](docs/harness/) and [`harness/README.md`](harness/README.md).

What shipped:

- **Separation.** The harness lives in its own directory and package
  (`mcp-siebel-harness`), with its own dependencies and CI. The server never
  imports it, nothing under `harness/` is in the server wheel, and the harness
  talks to mcp-siebel only through the public MCP interface. Both directions are
  pinned by tests. The server itself changed only in its version number.
- **Browser chat interface.** A Next.js chat (English and German) that streams
  answers, renders Markdown tables, shows tool calls, asks for confirmation
  before any tool that is not read-only, and keeps a conversation list.
- **Gateway functions.** A FastAPI backend-for-frontend: OIDC authorization code
  + PKCE against Keycloak (or a customer's IdP), tokens kept server-side and
  encrypted, refresh and logout, and one MCP connection per chat turn with the
  signed-in person's own token. This is the host-side sign-in that replaces the
  removed `authenticate` flow ([host integration guide](docs/harness/host-integration.md)).
- **Extended guardrails.** Configurable harness prompt after the server's
  instructions, per-role tool policy, a topic filter (rules, optionally a
  classifier), request/size/round limits, and an audit log with an admin view.
- **LLM providers.** OpenAI-compatible and Anthropic, selected by configuration;
  a scripted `llm-mock` for tests.
- **Container stack.** Traefik (mkcert locally), an example Keycloak realm, mcp-siebel in
  `oauth2` mode, a Siebel mock that introspects every token, and a
  `customer-idp` profile for a customer's own Keycloak with the
  [integration guide](docs/keycloak-integration.md). Replaces `dev/edge-sandbox/`.
- **Evaluation tooling.** EN/DE prompt suites, a suite runner, ground-truth and
  tool-smoke scripts, edge checks, and a self-hosted-runner end-to-end workflow.

Not done in 0.3.0 (carried forward as open items, not commitments): full suite
runs with a real model and a real Siebel, the end-to-end workflow on a real
runner, and the public-domain (`poc`) and `real-siebel` variants, which are
written up as checklists in [`docs/harness/deploy-poc.md`](docs/harness/deploy-poc.md)
and have not been executed.

## 0.4.0 — CLI, operability & publishing

**Theme:** make the server easy to check, run and install.

- **`mcp-siebel --list-tools`** — prints the resolved tool set with kind and
  enabled state.
- **`mcp-siebel --check-config`** — validates env, the configuration file
  and the tool spec without starting a server. It exits non-zero on failure
  so it works in CI.
- **`mcp-siebel --validate-spec <file>`** — validates an external spec against
  the schema.
- **`/ready` vs `/health` split** — `/health` means the process is up;
  `/ready` means Siebel and, in OAuth2 mode, the IdP are reachable.
- **Structured logs** — the existing correlation id plus a documented log
  format, so a host can ingest them.
- **Enable PyPI publishing in the release workflow** — the workflow already
  cuts a GitHub Release on a `v*` tag; the deferred PyPI step is turned back
  on, replacing the git-install instructions.
- **Published container image** — an image for the HTTP transport,
  stateless and single-replica by default.
- **Housekeeping** — remove or wire up the unused `max_queue_depth` setting.

## 0.5.0 — Extensibility

**Theme:** let a host project adapt mcp-siebel to its own needs without forking
or patching it.

- **External tool specs** — a host supplies its own tool-spec file that is
  layered over the bundled one: it can add tools, override descriptions and
  schemas, and switch tools on or off via `enabled`. The bundled spec stays
  untouched, and the existing validation, fail-closed `enabled` and
  hot-reload rules apply to the combined result.
- **Embedding guide** — documentation for integrating the server into another
  project, covering both ways of running it (mounted in a host app, or as a
  separate sidecar process). It lists which environment variables, config
  and spec files the host owns, and what the server guarantees. 0.2.3 ships
  the edge and auth part of it.

## 0.6.0 — MCP surface & observability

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
- **Record-kind map** — an operator map from record kinds (for example
  "service request") to Business Objects, so a model cannot answer from a
  substitute Business Object when the requested one is not exposed.
- **Child tables in `get_record_with_children`** — one table per child
  Business Component instead of one large flat record.

## Out of scope (host responsibility)

These belong to the architecture around the server. They are only revisited if
a host project shows it cannot handle them itself.

- **Redis `SessionStore`** — shared session state for multiple replicas.
- **Per-key scopes and rate limits** — better enforced at the gateway or
  reverse proxy.
- **Multi-tenancy** — one process serving several Siebel backends. Run one
  instance per Siebel instead.
