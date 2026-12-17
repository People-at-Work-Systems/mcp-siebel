# Harness targets (release 0.3.0 — PLAN.md section 8.1). The E2E and
# evaluation targets ship in WP5/WP8. `test` runs the harness backend and
# frontend checks from a clean state.

COMPOSE := docker compose -f harness/deploy/compose.yaml

.PHONY: certs up down test e2e eval

certs:
	bash harness/deploy/certs/scripts/certs.sh

up:
	$(COMPOSE) --profile example-idp up -d

down:
	$(COMPOSE) --profile example-idp down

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
