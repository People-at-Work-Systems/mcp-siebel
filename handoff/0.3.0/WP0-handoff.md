# WP0 handoff — prerequisites on `main`, branch, handoff files

## State

- Branch / last commit: `feat/0.3.0-harness`, tip = this handoff commit;
  branched from `main` @ `74a8da3`.
- Commits of this WP:
  - `efb091b` fix(ci): provide SIEBEL_SSO_DEV_USER for the stdio isolation
    check (fast-forwarded into `main` from `fix/ci-stdio-dev-user`)
  - `74a8da3` docs: Keycloak integration guide; the server's client id made
    explicit; token-exchange diagram in English (on `main`)
  - `chore(handoff): WP0 handoff` (this commit, on the branch: the plan,
    this handoff, `STATUS.md`, `DECISIONS.md`)
- Status: done

## What was built

- CI fix on `main`: `fix/ci-stdio-dev-user` (`efb091b`, one commit, the
  stdio-isolation job in `.github/workflows/ci.yml`) fast-forwarded into
  `main` as the maintainer chose when asked (recorded in `DECISIONS.md`).
  Nothing has been pushed; `origin/main` is still at `2e74283`.
- Keycloak documentation on `main` (PLAN.md section 3.2):
  - `docs/keycloak-integration.md` (new): guide for a customer's IT —
    objects K1–K10 with example IDs and settings, where to create them,
    the two information-exchange checklists, admin-console steps for
    K1–K9 plus the partial-import alternative, verification with
    placeholder `curl` commands, security notes, troubleshooting table.
  - `docs/oauth2_token_exchange.md`: rewritten in English (was German-only
    with uncoloured `rect` lines); introduction, full sequence diagram
    with every `rect` coloured, and a table naming which Keycloak client
    appears at which step.
  - `docs/deployment-edge.md` ("Keycloak steps") and
    `docs/configuration.md` (`oauth2.downstream.client_id` / `audience`,
    `oauth2.inbound.audience`, `oauth2.identity.login_claim`): state
    explicitly that `mcp-siebel` is the example ID of the server's own
    confidential client, that it must match the Keycloak client the
    deployment creates, and link the guide.
  - `README.md`: one pointer to the guide in the Configuration section.
- Branch `feat/0.3.0-harness` created from `main` @ `74a8da3`.
- `handoff/0.3.0/`: `PLAN.md` (the plan, byte-identical to
  `/Users/uritter/Downloads/mcp-siebel-0.3.0-harness-plan.md`), `STATUS.md`
  (WP0 done, WP1–WP9 open), `DECISIONS.md` (one entry, the merge method),
  this handoff.

## How to verify (must pass at the start of the next session)

- `cd "/Users/uritter/Development/PaW Development/mcp-siebel" && git status --short` → clean, on `feat/0.3.0-harness`
- `git log --oneline -5` → the handoff commit, then `74a8da3` (docs: Keycloak integration guide…), then `efb091b`, then `2e74283`
- `diff "/Users/uritter/Downloads/mcp-siebel-0.3.0-harness-plan.md" handoff/0.3.0/PLAN.md` → no output (the plan is unchanged)
- `uv run python -m pytest -q` → 763 passed
- `uv run ruff check src tests` → All checks passed
- `uv run mypy src` → Success: no issues found in 36 source files

## Deviations from PLAN.md

- none (the fast-forward merge was the maintainer's choice among the options
  PLAN.md section 3.1 left open — recorded in `DECISIONS.md`: yes)

## Known issues and open points

- `efb091b` and `74a8da3` exist only locally — `origin/main` is still at
  `2e74283`. GitHub CI has not run on either commit yet. Impact: none for
  WP1 (local work). Suggested handling: the maintainer pushes `main` when
  ready and checks that CI is green there before the release merge.
- `docs/keycloak-integration.md` section 4(b) references
  `harness/deploy/keycloak/customer-partial-import.example.json`, which is
  created in WP2. The reference is deliberately forward-looking (the guide
  says the file ships with the 0.3.0 harness stack).
- Open items O1–O7 (PLAN.md section 16) are unchanged; O1 (MIT permission
  from the customer-test author) must be confirmed before the release.

## Environment notes

- Repository: `/Users/uritter/Development/PaW Development/mcp-siebel`;
  Python 3.12 via `uv sync --extra dev`. No ports, hostnames, certificates
  or secret `.env` values are involved in WP0.

## Next work package

- WP1 — Skeleton (PLAN.md section 13): `harness/` layout, backend package
  with config and health, frontend skeleton with i18n and Tailwind,
  Makefile targets, separation tests.
- Inputs it relies on from this WP: branch `feat/0.3.0-harness` with
  `handoff/0.3.0/PLAN.md` (the contract — especially sections 8.1, 8.2, 12,
  15), `STATUS.md`, `DECISIONS.md`; the server's `CLAUDE.md` conventions.
- First steps:
  1. Read `CLAUDE.md`, `handoff/0.3.0/PLAN.md` (sections 8.1, 8.2, 12, 13),
     `STATUS.md`, `DECISIONS.md`, this handoff; verify with the commands
     above.
  2. Decide up front whether WP1 fits one session; if not, split it
     (recorded in `STATUS.md` + `DECISIONS.md`) before starting.
  3. Create `harness/backend` (package `mcp-siebel-harness`, import name
     `mcp_siebel_harness`, Python 3.12) with `config.py` (JSON config +
     env overrides, unknown keys fail, secrets only from env) and `app.py`
     (FastAPI app + `/health`), with tests; create `harness/frontend`
     (Next.js App Router, `output: "export"`, TypeScript, Tailwind, i18n
     string files `en`/`de` complete) and `harness/README.md`.
  4. Add the Makefile targets at the repo root (`certs`, `up`, `down`,
     `test`, `e2e`, `eval` — stubs allowed where the stack does not exist
     yet) and the separation tests (server wheel contains nothing from
     `harness/`; no cross-imports in either direction).
  5. Run the checks (`pytest`/`ruff`/`mypy` for the backend; npm lint,
     typecheck, build for the frontend), commit, write `WP1-handoff.md`,
     update `STATUS.md`/`DECISIONS.md`, print the start prompt for WP2.
- Watch out for:
  - The harness never imports `mcp_siebel`; the server never imports the
    harness; nothing from `harness/` may end up in the server wheel —
    tests must pin this (PLAN.md section 12.1).
  - Keep harness dependencies out of the server's stdio import path
    (`tests/test_packaging.py` pattern).
  - Match the repo's conventions: English everywhere, `from __future__
    import annotations`, `_`-prefixed internal helpers.
  - The frontend must build as a static export from the start, and both
    i18n files must be complete (a test checks that).
