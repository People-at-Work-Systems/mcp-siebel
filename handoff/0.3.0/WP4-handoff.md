# WP4 handoff — MCP client, LLM providers, agent loop, streaming API, conversation storage

## State
- Branch / last commit: feat/0.3.0-harness @ tip = this handoff commit
- Commits of this WP:
  - `f54cfdf` feat(harness): WP4 — MCP client, LLM providers, agent loop, chat API, conversation storage
  - `c78c741` feat(harness): WP4 — llm-mock in the stack, LLM settings via .env, chat-turn check
  - `chore(handoff): WP4 handoff` (this commit)
- Status: done, except one item that needs the maintainer's OK: the run with a **real** LLM provider (see "Known issues").

## What was built
- `harness/backend/src/mcp_siebel_harness/mcp_client.py`: `McpSession` — official MCP SDK (2.x) over Streamable HTTP; `Authorization: Bearer` set on **every** HTTP request from a token provider (`AuthService.fresh_access_token`), never cached; `ToolInfo` (name, description, schema, `read_only` from `readOnlyHint is True`, `destructive`); `ToolOutput(text, is_error)`; connection/protocol failures → `McpUnavailableError` with one fixed user-safe message.
- `llm/`: neutral `Message`/`ToolCall`/`ToolDef` and streamed `TextDelta`/`ToolCallReady`/`Finished`; `openai_compat.py` (`/chat/completions`, fragment assembly) and `anthropic.py` (Messages API, `tool_use`/`tool_result` blocks, merged results); `build_provider(config)`; `LlmError(kind)` with fixed messages (no bodies/keys).
- `agent.py`: `run_turn` — rounds up to `max_tool_rounds`, truncation to `max_tool_result_chars` with a note, `isError` results passed to the model, tools not on the offered list refused, **confirmation pause for every tool without `readOnlyHint: true`**, failures record only complete exchanges plus an assistant note.
- `chat.py`: `ChatService` — a turn runs as a task feeding a queue; SSE framing and 15 s keep-alives; confirmations via futures (300 s timeout = deny); cancel on stream close; one turn per conversation; system prompt = server instructions + harness prompt (`prompts/harness-system.md` or `guardrails.system_prompt_path`).
- `store/`: migration 2 (`conversations`, `messages`), `ConversationStore` — every method filters on the owner's `sub`; frozen instructions + tool list written once.
- `api/chat.py` (under `/api`, CSRF on every unsafe call): conversation CRUD, streamed `POST …/messages`, `POST …/confirmations/{call_id}`.
- Stack: `deploy/llm-mock/` (scripted OpenAI-compatible model), compose `llm-mock` service, `HARNESS_LLM_*` in `.env` → harness provider/base URL/model/key; `eval/chat_turn_check.py`.
- Tests: 56 new backend tests (128 total): providers (OpenAI + Anthropic, recorded-style SSE), MCP client against a real in-process MCP server, agent loop, store isolation, chat API (streaming, persistence, frozen tools, confirmation, cancel, ownership, CSRF, token-leak test — mutation-checked), llm-mock through the harness adapter, startup LLM checks.

## How to verify (must pass at the start of the next session)
- `git status --short` clean (ignore the stray `harness/backend/.pyproject.toml.swp` vim swap file — not mine, not committed); `git log --oneline -4` → this commit, `c78c741`, `f54cfdf`, `9aeacd1`.
- Stack down: `make down`; `uv run python -m pytest -q` → 765 passed; `make test` → backend 128 passed, ruff/mypy clean, frontend lint/i18n/typecheck/build green.
- `harness/deploy/.env`: as in WP3 (Fernet `HARNESS_ENCRYPTION_KEY`); the new `HARNESS_LLM_PROVIDER/BASE_URL/MODEL` have working defaults (llm-mock) if absent — compare with `.env.example`.
- `make up` (**then** `docker compose -f harness/deploy/compose.yaml --profile example-idp build harness llm-mock && … up -d harness llm-mock` if either source changed — `up -d` does not rebuild existing images). From `harness/backend` with `.env` exported (`set -a; . ../deploy/.env; set +a`):
  - `uv run python ../eval/chat_turn_check.py --user cable --other-user ccheng` → "CHAT TURN OK" (cable sees `Total records: **12**`, ccheng `**3**`);
  - `uv run python ../eval/bff_login_check.py --user cable --expect-roles siebel-reader` → "BFF LOGIN FLOW OK";
  - `uv run python ../eval/external_mcp_client.py --user cable` → "EXTERNAL MCP CLIENT FLOW OK".

## Deviations from PLAN.md
- One MCP session per **turn** instead of per harness session (tool list frozen per conversation in the DB) — recorded (yes).
- `httpx2` instead of `httpx` for the harness's own HTTP code — recorded (yes).
- Real-provider run not executed — recorded (yes).
- Otherwise as PLAN.md 8.4/13; WP4 was not split (recorded).

## Known issues and open points
- **Real provider not exercised.** `OPENAI_API_KEY` is set in the shell the session ran in; I did not use it (it would send prompts to an external service with the maintainer's key). To run it, with the maintainer's OK: set in `harness/deploy/.env` `HARNESS_LLM_BASE_URL=https://api.openai.com/v1`, `HARNESS_LLM_MODEL=<model>`, `HARNESS_LLM_API_KEY=<key>`, recreate the harness container, then `chat_turn_check.py --real-llm`. For Anthropic: `HARNESS_LLM_PROVIDER=anthropic`, `HARNESS_LLM_BASE_URL=https://api.anthropic.com`. Adapters are verified only against recorded-style fixtures I wrote from the public API docs, not against live responses — expect to adjust small things (O5).
- The harness container logs every outgoing request URL at INFO via the `httpx2` logger (no tokens/headers, but URLs) — fine for a PoC; consider WARNING in WP9/WP6 audit work.
- A session that ends *during* a long turn (idle/absolute timeout, refresh refused) surfaces as the generic `mcp_unavailable` message, not as "please sign in again". WP5/WP6 may want a distinct event.
- Per-process state (turn registry, refresh locks, JWKS cache) assumes one uvicorn worker — document in WP9.
- The UI gate from WP3 and anything chat-related in a real browser is still unverified (WP5's Playwright; the mkcert CA must be trusted there).
- The server's `instructions` are stored with the frozen tool list; a hot-reloaded server spec only reaches existing conversations after a new conversation is started (by design).
- `depends_on: keycloak` on profile-less services still needs restructuring for `customer-idp` (WP7); K4 introspection switch note still owed to the WP7 guide. Open items O1–O7 unchanged.

## Environment notes
- Harness: port 8300 internal; LLM via env (`HARNESS_LLM__PROVIDER/BASE_URL/MODEL`, key `HARNESS_LLM_API_KEY`); llm-mock at `http://llm-mock:8080/v1` (rules in `deploy/llm-mock/llm_mock.py`; `LLM_MOCK_SCRIPT` can replace them; prompts containing "slowly" stream a word every 200 ms).
- `kcadm` recipe used for the real refresh test: `docker exec mcp-siebel-harness-keycloak-1 /opt/keycloak/bin/kcadm.sh update realms/siebel-example -s accessTokenLifespan=90 --no-config --server http://localhost:8080 --realm master --user … --password …` (restore 300 afterwards).

## Next work package
- WP5 — Chat UI: streaming, Markdown tables, tool cards, confirmation dialog, conversation list, EN/DE (PLAN.md 8.6, 13; suggested split WP5a chat basics/streaming/Markdown, WP5b tool cards/confirmation/conversation list/i18n — decide at the start and record it).
- Inputs it relies on from this WP — the API contract (all under `/api`, cookie session, unsafe requests need header `X-CSRF-Protection: 1`):
  - `GET /conversations` → `[{id,title,created_at,updated_at}]`; `POST /conversations {title?}` → 201 summary; `GET /conversations/{id}` → summary + `messages:[{role,content,tool_calls:[{id,name,arguments}],tool_call_id,tool_name,is_error,meta,created_at}]`; `PATCH {title}`; `DELETE` → 204. Foreign/unknown ids → 404.
  - `POST /conversations/{id}/messages {content}` → `text/event-stream`; 413 too long, 409 a turn is running, 404 unknown. Events (`event: <type>\ndata: <json>`): `turn {conversation_id}`; `text {delta}`; `tool_call {id,name,arguments,needs_confirmation}`; `confirmation_required {id,name,arguments}`; `tool_result {id,name,content,is_error, duration_ms?, truncated?, confirmation?: "approved"|"denied", refused?}`; `done {}`; `error {code,message}` with codes `llm_auth|llm_rate_limit|llm_unavailable|llm_bad_request|llm_protocol|mcp_unavailable|round_limit|internal`. The stream ends after `done` or `error`. Read it with `fetch` + a stream reader (EventSource cannot POST).
  - `POST /conversations/{id}/confirmations/{call_id} {approve: bool}` → 204 (404 if nothing pending). The turn waits on it; no answer within 300 s = denied.
  - Stored assistant messages with `meta.note == true` are system notes ('⚠ …') — render them distinctly. Tool messages carry `meta` (duration, truncation, confirmation outcome). `/api/me` is unchanged.
  - `harness/eval/chat_turn_check.py` shows a complete client of this API (sign-in, streaming parse).
- First steps: 1) verify as above; 2) decide/record the WP5 split; 3) build the chat page against the contract (stream reader, message list, Markdown + GFM tables via react-markdown/remark-gfm); 4) tool cards and the confirmation dialog (`confirmation_required` → POST confirmations); 5) conversation list/rename/delete; EN/DE keys (extend `src/i18n/*.json`, `npm run check:i18n`); 6) Playwright with the mkcert root CA trusted (`NODE_EXTRA_CA_CERTS` or a Chromium launch arg for the test CA — do not disable certificate validation).
- Watch out for: the frontend is a static export (no server render of user data; fetch after load); the session cookie is `__Host-`/Secure so the UI must be opened on `https://chat.localhost`; `up -d` does not rebuild images; the UI build lives in the Docker image (`Dockerfile.harness` copies `/ui/out`), so UI changes need `docker compose … build harness`; the write tools are disabled in the bundled spec, so a confirmation dialog can only be exercised in E2E with a spec that enables one (WP6/WP8 own that) — for WP5 use the backend tests' fake or a unit-level mock of the SSE stream; Next 16 + Tailwind 4 versions are pinned (WP1 decision).
