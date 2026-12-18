# Harness configuration

The harness reads one JSON file named by `HARNESS_CONFIG`, plus environment
overrides. It mirrors how the server is configured
([`docs/configuration.md`](../configuration.md)): read once at startup, never
hot-reloaded.

**Precedence:** environment variables → `.env` → the JSON file → defaults.

## Rules

- **Secrets never live in the file.** The file names the *environment variable*
  that holds a secret (`oidc.client_secret_env`, `llm.api_key_env`,
  `storage.encryption_key_env`). A key that looks like a secret value
  (`secret`, `token`, `password`, `api_key`, `credential`, `key` or such a
  suffix; `*_env` is fine) fails startup with the file and key named.
- **Unknown keys fail closed**, at the top level and inside every section.
  Keys starting with `_` or `$` are comments.
- **Environment overrides** use the prefix `HARNESS_` and `__` between section
  and key: `HARNESS_LLM__MODEL=…`, `HARNESS_GUARDRAILS__TOPIC_FILTER__MODE=rules+llm`.
- **Startup checks** (`validate_for_serving`): `public_base_url` (must be
  `https://` — the session cookie is `Secure`), `oidc.issuer`, `oidc.client_id`
  and `llm.model` are required, and `llm.base_url` for the OpenAI-compatible
  provider. A missing value aborts startup instead of failing at the first
  sign-in.

The file for the local example stack is
[`harness/deploy/harness.config.example.json`](../../harness/deploy/harness.config.example.json).
The JSON Schema of the file is generated from the models
(`harness/backend/dev/generate_config_schema.py` →
`harness/backend/src/mcp_siebel_harness/config.schema.json`) and kept in sync by
a test; point an editor at it for completion.

## Keys

| Key | Default | Meaning |
|---|---|---|
| `public_base_url` | — | Public URL of the harness, e.g. `https://chat.localhost`. Used for redirect URIs. |
| `oidc.issuer` | — | Exactly the `iss` of the tokens. |
| `oidc.client_id` | — | The harness's confidential client (K5). |
| `oidc.client_secret_env` | `HARNESS_OAUTH_CLIENT_SECRET` | Name of the variable holding the client secret. |
| `oidc.scopes` | `openid profile mcp:siebel` | Requested scopes. `mcp:siebel` puts the server's audience into the token. |
| `oidc.role_claim` | `realm_access.roles` | Dot path of the roles in the access token. |
| `oidc.login_claim` | `siebel_user` | Claim with the Siebel login (shown in `/api/me`; the server resolves the authoritative login from the same claim). |
| `mcp.url` | `https://mcp.localhost/mcp` | The MCP endpoint. |
| `mcp.ca_bundle` | empty | CA bundle for the MCP endpoint when its certificate is not publicly trusted. |
| `llm.provider` | `openai_compat` | `openai_compat` (`/chat/completions`) or `anthropic` (Messages API). |
| `llm.base_url` | empty | Provider base URL (required for `openai_compat`). |
| `llm.model` | — | Model id. |
| `llm.api_key_env` | `HARNESS_LLM_API_KEY` | Name of the variable holding the API key. |
| `llm.max_tokens` / `llm.temperature` | 4096 / 0.2 | Sampling limits. |
| `guardrails.system_prompt_path` | empty | Your own harness prompt; empty = the bundled `prompts/harness-system.md`. It follows the server's instructions and cannot remove them. |
| `guardrails.roles` | reader / writer / admin | Role → `allow`/`deny` lists. See [guardrails.md](guardrails.md). |
| `guardrails.admin_role` | `harness-admin` | Role that may open the audit view. Grants no tool access. |
| `guardrails.topic_filter.mode` | `rules` | `rules`, `rules+llm` or `off`. |
| `guardrails.topic_filter.rules_path` | empty | Your own rules file; empty = the bundled `topic_rules.json`. |
| `guardrails.topic_filter.classifier_model` | empty | Model for `rules+llm` classification. |
| `guardrails.limits.max_tool_rounds` | 15 | Tool rounds per turn. |
| `guardrails.limits.requests_per_minute_per_user` | 20 | Chat requests per minute per person. |
| `guardrails.limits.max_message_chars` | 8000 | Message length (413 above). |
| `guardrails.limits.max_tool_result_chars` | 20000 | Characters of a tool result passed to the model. |
| `audit.retention_days` | 90 | Audit rows older than this are deleted. |
| `storage.sqlite_path` | `harness.db` | SQLite file (`/data/harness.db` in the stack). |
| `storage.encryption_key_env` | `HARNESS_ENCRYPTION_KEY` | Name of the variable holding the Fernet key for tokens at rest. Changing the key ends every stored session. |
| `session.idle_timeout_minutes` | 60 | Idle limit of the harness's own session. |
| `session.absolute_timeout_hours` | 12 | Absolute limit. |
| `ui.default_language` | `en` | `en` or `de`. |
| `ui.static_dir` | empty | Directory of the built UI; empty = API only. |

## Environment variables of the stack

`harness/deploy/.env` (copied from `.env.example`) feeds compose, which passes
the relevant values into the harness as the overrides above. The ones you will
touch: `HARNESS_ENCRYPTION_KEY` (a Fernet key — the file shows the one-liner),
`HARNESS_LLM_PROVIDER` / `_BASE_URL` / `_MODEL` / `_API_KEY` (default: the
scripted llm-mock), `HARNESS_TOPIC_FILTER_MODE`, and the `IDP_*` block for a
customer's IdP ([`deploy-poc.md`](deploy-poc.md)). Never commit the filled-in
`.env`.
