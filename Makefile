# Harness targets (release 0.3.0 — PLAN.md section 8.1). The container stack
# (certs/up/down) ships in WP2; the E2E and evaluation targets in WP5/WP8.
# `test` runs the harness backend and frontend checks from a clean state.

.PHONY: certs up down test e2e eval

certs:
	@echo "make certs ships in WP2 (container stack: mkcert certificates for *.localhost)"
	@exit 1

up:
	@echo "make up ships in WP2 (container stack: traefik, keycloak, mcp-siebel, mock, harness)"
	@exit 1

down:
	@echo "make down ships in WP2 (container stack)"
	@exit 1

test:
	cd harness/backend && uv run python -m pytest -q
	cd harness/backend && uv run ruff check src tests dev
	cd harness/backend && uv run mypy src
	cd harness/frontend && npm run lint
	cd harness/frontend && npm run check:i18n
	cd harness/frontend && npm run typecheck
	cd harness/frontend && npm run build

e2e:
	@echo "make e2e ships in WP5/WP8 (Playwright against the compose stack)"
	@exit 1

eval:
	@echo "make eval ships in WP8 (evaluation suites against the stack)"
	@exit 1
