# WP7 handoff — Customer IdP: profile, Keycloak guide, PoC deployment doc

## State
- Branch / last commit: feat/0.3.0-harness @ tip = this handoff commit
- Commits of this WP:
  - `cb885c9` feat(harness): WP7 — customer-idp profile (IdP from .env, templated mcp-siebel config, idp-check), idp_verify.py
  - `01e7de1` docs: WP7 — Keycloak guide completed (Keycloak 26.8 findings, harness settings, scripted verification, troubleshooting) and docs/harness/deploy-poc.md
  - `chore(handoff): WP7 handoff` (this commit)
- Status: done (WP7 was not split)

## What was built
- `harness/deploy/compose.yaml`: profile `customer-idp` (one-shot `idp-check`); `mcp-siebel`, `siebel-mock`, `harness` depend on `keycloak` **and** `idp-check` with `required: false` (YAML anchor `x-idp-ready`), so exactly the IdP that exists is waited for. IdP values come from `.env` with the example realm as default: `IDP_ISSUER`, `IDP_MCP_CLIENT_ID` (K1), `IDP_HARNESS_CLIENT_ID` (K5), `IDP_INTROSPECT_CLIENT_ID` (K4), `IDP_SIEBEL_AUDIENCE` (K3), `IDP_LOGIN_CLAIM` (K7), `IDP_ROLE_CLAIM`, `MCP_AUDIENCE`, `MCP_REQUIRED_SCOPE`, `MCP_ENVIRONMENT`, `SIEBEL_BASE_URL`, `HARNESS_PUBLIC_BASE_URL`, `CA_BUNDLE_FILE`, `HARNESS_CONFIG_FILE`. Documented (commented) in `.env.example`.
- `harness/deploy/keycloak/idp_check.py`: discovery fetch with the stack's trust store, issuer match, required endpoints; plain failure messages.
- `harness/deploy/mcp-siebel/config.template.json` + `render_config.py` (replaces `config.json`): the server's `auth` section has no env overrides, so the config is rendered at container start from `${NAME:-default}` strings (structure parsed, never textually edited). Defaults render to exactly the old file.
- `Makefile`: `make up-customer-idp` / `down-customer-idp`.
- `harness/eval/idp_verify.py`: the guide's section 5 as a script (user token claims, exchange as K1, introspection as K4, `get_signed_in_user`), from `--access-token` or `--login USER` (example realm), secrets from the environment, a hint per failure.
- `harness/backend/tests/test_deploy_profiles.py` (11 tests): which services each profile holds, `required: false` dependencies, no unconditional dependency on the example Keycloak, template defaults = example realm, customer values from the environment, empty → default, unresolved reference refused, no JSON break-out.
- `docs/keycloak-integration.md` completed: "Behaviours verified on Keycloak 26.8" (the four findings: `basic`/`sub`, K1 audience scope, Siebel scopes on sign-in clients too, K4 introspection switch), step-by-step additions, section 4c (harness settings that must match the realm, incl. `guardrails.roles`/`admin_role`), scripted verification, 9 new troubleshooting rows.
- `docs/harness/deploy-poc.md`: customer-idp (prepare, `.env`, private CA, start, verify, rehearsal with the example Keycloak as "external"), real-Siebel checklist, public-domain + Let's Encrypt checklist, operating notes. `harness/README.md` and the Traefik comment point to it.

## How to verify (must pass at the start of the next session)
- `git status --short` clean (ignore the stray `harness/backend/.pyproject.toml.swp`); `git log --oneline -4` → this commit, `01e7de1`, `cb885c9`, `4a0df0f`.
- `make test` → backend 182 passed, ruff/mypy clean, i18n ok (85 keys), `next build` ok, UI tests 15 passed. `uv run python -m pytest -q tests/test_harness_separation.py tests/test_packaging.py` → 6 passed.
- `make certs` done and `harness/deploy/.env` as before; `make up` then `make e2e` → 8 passed (re-run in this session after the template change).
- The customer-idp rehearsal, exactly as `docs/harness/deploy-poc.md` section 1.5 (it needs the stack **down** first): `make down`; start `keycloak-db keycloak keycloak-setup` alone; export the `IDP_*`/`CA_BUNDLE_FILE` values from the doc; `make up-customer-idp`; then with `.env` loaded (`set -a; . harness/deploy/.env; set +a`): `IDP_VERIFY_PASSWORD="$KC_SAMPLE_PASSWORD" uv run python harness/eval/idp_verify.py --login ccheng` → `IDP VERIFICATION OK`; `external_mcp_client.py --user mnash`, and from `harness/backend` `../eval/bff_login_check.py --user ccheng --expect-roles siebel-reader,siebel-writer`, `../eval/chat_turn_check.py --user cable --other-user ccheng` → all OK. Afterwards unset the exports and `make up` to return to the default stack.

## Deviations from PLAN.md
- `poc` and `real-siebel` are documented checklists in `docs/harness/deploy-poc.md`, not compose profiles, and labelled "not executed" — WP7's row only requires `customer-idp`, and ACME cannot run here — recorded in DECISIONS.md (yes).
- `customer-idp` carries a one-shot `idp-check` that the plan does not mention; the example-Keycloak trio is in `example-idp` (WP2a decision) — recorded (yes).
- mcp-siebel's config file became a template (planned in PLAN.md 9 as "generated or templated") — recorded (yes).

## Known issues and open points
- **No Docker disk was the cause of a scare in this session**: the Docker Desktop disk image was 100 % full (252 GB, 0 free) and the stack's Postgres and SQLite failed; the maintainer enlarged it and Docker came back **empty** (all images, volumes and containers gone — the example realm is re-imported on first start, so nothing of the project was lost). Nothing was pruned by this session.
- `poc` (Traefik routers with real hostnames, `certResolver: letsencrypt`, aliases, DNS/firewall) is a hand-edit checklist; it is unverified and a good candidate for the first real customer PoC run, or for a templated Traefik config if the maintainer wants a one-command profile.
- With a real Siebel the mock keeps running idle; harmless, but a `real-siebel` profile could stop it.
- `rules+llm` in the stack still needs an llm-mock rule for the classifier prompt (WP6 note) — natural to do in WP8 with the eval smoke.
- `idp_verify.py --login` and the other `eval/` scripts post the example realm's HTML login form — test realm only; with MFA a captured token (`--access-token`) is the way.
- WP4/WP6 notes unchanged: harness logs outgoing URLs at INFO via `httpx2`; mid-stream session expiry shows the generic `mcp_unavailable` note; the real-provider run (WP4) is still pending the maintainer's OK; one uvicorn worker assumed; blocked messages are in the audit log (privacy note for WP9).
- Open items O1–O7 unchanged. O2 now has a verified basis in the guide (the four Keycloak 26.8 findings), but the verification step stays mandatory per customer.

## Environment notes
- New `.env` keys are all optional with example-realm defaults (see `.env.example`, "customer-idp profile"). `CA_BUNDLE_FILE` is relative to `harness/deploy/`; `harness/deploy/certs/*.pem` is git-ignored (so a `ca-bundle.pem` stays out of git).
- The scripts under `harness/eval/` expect the exported `.env` and, for the stack hostnames, the mkcert root CA (`--ca` defaults to `harness/deploy/certs/rootCA.pem`, or to `CA_BUNDLE_FILE` relative to `harness/deploy/`).
- `make e2e-stack` / `make e2e` leave mcp-siebel on the write-enabled spec until the next `make up`.
- Docker was reset during this session; first builds after that re-pull base images.

## Next work package
- WP8 — Evaluation tooling ported; E2E workflow and runner doc (PLAN.md sections 5.2, 11, 12.2, 13).
- Inputs it relies on from this WP: `harness/eval/` as it stands (`bff_login_check.py`, `chat_turn_check.py`, `external_mcp_client.py`, `idp_verify.py`), the `test` profile idea (llm-mock always, deterministic — llm-mock is already profile-less and always started), `make e2e`, `.env` handling in the stack, the write-enabled spec generator `deploy/mcp-siebel/make_e2e_spec.py`.
- First steps: 1) verify as above; 2) read PLAN.md sections 5.2, 11, 12.2 and the customer-test package at `/Users/uritter/Downloads/mcp-siebel-puf-handoff-2026-12-16/` (backslash file names — quote them); 3) port the prompt suites (EN P01–P10, DE D01–D13) to `harness/eval/suites/en.json`/`de.json` with the plan's replacements (`get_signed_in_user` instead of `authenticate`, the create-account decline, the service-request check, one off-topic prompt per language), then `run_suite.py` (signs in through the real login redirects, per-turn checks, JSON report), `siebel_truth.py` (tokens from `eval-direct`, example realm only) and `tool_smoke.py`; fill the Makefile `eval` target; 4) add the llm-mock rules the smoke subset needs (including the topic classifier prompt for `rules+llm`, WP6 note) and add a `test` profile only if it does something; 5) write the `e2e` job in `.github/workflows/harness.yml` (self-hosted labels, push-to-branch and `workflow_dispatch` only, never `pull_request`; throwaway CA; always `down -v`) and `docs/harness/ci-runner.md`; run the full E2E + eval smoke locally.
- Watch out for: O1 (publishing the ported material needs the author's agreement — add the attribution in `harness/README.md`, flag the open item, do not claim it is cleared); the `eval-direct` client exists only in the example realm and must stay out of the partial-import file; scripts post the login form (test realm only); `make e2e` and the eval smoke both need the write-enabled spec stack; the runner doc is for a human to perform — do not register or start any runner; compose `up -d` does not rebuild (`--build`); the real-LLM suite run is manual and needs the maintainer's OK to use an API key.
