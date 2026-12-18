# WP5 handoff — Chat UI: streaming, Markdown tables, tool cards, confirmation dialog, conversation list, EN/DE

## State
- Branch / last commit: feat/0.3.0-harness @ tip = this handoff commit
- Commits of this WP:
  - `44c86d9` feat(harness): WP5 — chat UI: streaming, Markdown tables, tool cards, confirmation dialog, conversation list, EN/DE
  - `chore(handoff): WP5 handoff` (this commit)
- Status: done (WP5 was not split)

## What was built
- `harness/frontend/src/lib/api.ts`: typed client of the WP4 API (cookie session, CSRF header on unsafe calls, 401 → `/auth/login`); `parseSse` (pure) and `sendMessage` (async generator over a `fetch` stream; aborting the signal cancels the turn server-side).
- `src/lib/model.ts`: the display model — `fromStored` (a stored conversation) and `applyEvent` (live events) produce the same `Item[]` (user / assistant / assistant note / tool); `settle` ends unfinished tools; `pendingConfirmation`.
- `src/components/`: `Markdown` (react-markdown + GFM tables; raw HTML shown as text; **images never rendered**, alt text only; links `noopener noreferrer`), `ToolCard` (collapsible `<details>`: name, status, duration, arguments, result preview ≤ 4000 chars, truncation note), `ConfirmDialog` (native modal `<dialog>`; "Decline" focused first; Escape = decline), `Sidebar` (select, new, inline rename, delete with `window.confirm`).
- `src/app/page.tsx`: the chat page — session gate, conversation list, message log (`role="log"`), composer (Enter sends, Shift+Enter newline, IME-safe), Stop button, error line, EN/DE switch. A conversation is created on the first send, not when "New conversation" is clicked.
- `src/i18n/en.json`, `de.json`: 55 keys each (`npm run check:i18n`).
- Tests (Playwright; `playwright.config.ts` has two projects):
  - `ui` — `e2e/ui.spec.ts` + `e2e/model.spec.ts` against `e2e/fake-bff.ts` (a node http fake of the BFF serving `out/`; no Docker). Covers tables/no-image, streaming + Stop, confirmation approve/decline/Escape, failed turn note (also after reload), German, conversation select/rename/delete; unit tests of `parseSse` and the model. Runs in `make test` and in the CI `frontend` job (`npx playwright install --with-deps chromium`).
  - `stack` — `e2e/stack.spec.ts` against `https://chat.localhost` (real Keycloak login, real tool call through mcp-siebel with llm-mock): cable → count 12 + tool card + reload; list question; ccheng → 3; language switch, rename, delete, sign-out, old session → 401. Each test empties the user's conversation list first. Runs via `make e2e` (stack must be up).
- `Makefile`: `make test` now ends with `npm run test:ui`; `make e2e` runs `npm run test:stack`.

## How to verify (must pass at the start of the next session)
- `git status --short` clean (ignore the stray `harness/backend/.pyproject.toml.swp`); `git log --oneline -3` → this commit, `44c86d9`, `ab0232f`.
- `make down` (if up) then `make test` → backend 128 passed, ruff/mypy clean, i18n ok, `next build` ok, **12 UI tests passed**. (Server suite untouched by WP5: `uv run python -m pytest -q` at the repo root still 765.)
- `make up`; if the UI changed since the image was built: `docker compose -f harness/deploy/compose.yaml --profile example-idp build harness && … up -d harness`.
- `make e2e` → **4 passed**. Needs Chromium for the pinned Playwright: `cd harness/frontend && npx playwright install chromium` once.
- The WP3/WP4 checks from `WP4-handoff.md` still pass (`chat_turn_check.py`, `bff_login_check.py`, `external_mcp_client.py`; run from `harness/backend` with `.env` exported).

## Deviations from PLAN.md
- None against section 13's WP5 row. Details the plan left open are in DECISIONS.md (fake BFF for the confirmation dialog; certificate pin; image blocking; lazy conversation creation) — recorded (yes).

## Known issues and open points
- **Confirmation dialog only exercised against the fake BFF.** The bundled server spec disables every write tool, so the real stack never asks. WP6/WP8 need an E2E tool spec that enables one (PLAN.md 12.1: "a write tool (enabled in the E2E tool spec) asks `ccheng` for confirmation") and should add that test to `stack.spec.ts`.
- **Tables in the stack test are not asserted:** llm-mock echoes the raw tool text ("Total records: **12**"), so Markdown tables are covered by the `ui` project only.
- A session that expires **during** a stream still ends as the generic `mcp_unavailable` error note (WP4 open point); an expired session on any other API call now redirects to sign-in. A distinct event would need a backend change (WP6 candidate).
- No admin audit page yet (WP6), no "who am I" from `get_signed_in_user` (header shows the token's `username` and `siebel_login` claim from `/api/me`, as PLAN.md 8.6 allows).
- UI is visually plain by design (readable reference code); dark mode follows `prefers-color-scheme`. Not checked on a narrow/mobile viewport beyond the single-column CSS fallback; no automated accessibility audit (only labels, roles, focus styles, `role="log"`, native dialog).
- Real LLM provider run still pending the maintainer's OK (WP4 open point, unchanged).
- Open items O1–O7 unchanged; `customer-idp` profile `depends_on: keycloak` restructuring and the K4 introspection-switch note for the guide are still WP7.

## Environment notes
- Playwright `stack` project: password from `KC_SAMPLE_PASSWORD` (env or `harness/deploy/.env`); Chromium trusts only the stack's certificate via `--ignore-certificate-errors-spki-list=<sha256 of the leaf's SPKI>` computed in `playwright.config.ts` from `harness/deploy/certs/localhost.pem` (no blanket certificate bypass). Playwright's Node-side `page.request` does **not** get that pin — use in-page `fetch` (`page.evaluate`) or `page.goto`.
- `ui` project needs `npm run build` first (serves `out/`); the fake BFF listens on a random localhost port.
- Playwright compiles config/specs to CommonJS here (package is not `type: module`): use `__dirname`, not `import.meta`.

## Next work package
- WP6 — Guardrails: prompt, role policy, topic filter, limits, audit log + admin view (PLAN.md 8.5, 13; effort 2.5 PD — consider a split WP6a backend guardrails / WP6b audit log + admin view; decide at the start and record it).
- Inputs it relies on from this WP: the chat page and API client (`src/lib/api.ts`, `src/app/page.tsx`) for the admin audit page and for new error codes (rate limit, blocked topic) to render; the `ui` fake BFF and `stack` project as the places to add E2E checks; i18n files for new strings (keep EN/DE complete).
- First steps: 1) verify as above; 2) decide/record the split; 3) backend: role → tool policy applied to the frozen tool list in `chat.py`/`agent.py` (tools not allowed are not offered and are refused), topic filter (rules EN/DE, then `rules+llm` with a fake classifier in tests), requests/min per user, audit log table + retention; 4) `/api/admin/audit` for `harness-admin` only; 5) frontend: admin audit page (the static export currently has one route — add `/admin/` and a link shown only for `harness-admin`, roles are in `/api/me`), render blocked/rate-limit events; 6) an E2E tool spec enabling one write tool and the stack checks from PLAN.md 12.1 (ccheng confirmation, mnash audit view, cable cannot).
- Watch out for: `ConversationStore` methods filter on the owner's `sub` — audit queries need their own admin path; the static export serves only the routes that exist as pages (check FastAPI's static mount handles `/admin/` → `admin/index.html`); the harness image must be rebuilt after UI changes; per-process state assumes one uvicorn worker; `httpx2` (not `httpx`) in harness runtime code; Next 16 / Tailwind 4 pinned.
