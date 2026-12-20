# Makefile for running the JDAV Backend

.PHONY: run run_auth db test integration integration_up integration_down help
.DEFAULT_GOAL := run

run: ## spawn test mongo db and launch application in hot reload mode with authentication bypassed
	docker compose up -d mongo
	-NO_AUTH=1 uv run uvicorn depot_server.api:app --reload
	docker compose down

run_auth: ## spawn test mongo db and launch application in hot reload mode with auth as defined in settings
	docker compose run -d mongo
	uv run uvicorn depot_server.api:app --reload
	docker compose down

db: ## launch a mongo db in background
	docker compose up -d mongo

test: ## run the unittests
	uv run --locked pytest tests/unittest

IT_COMPOSE := docker compose -f tests/integration/docker-compose.yaml -p depot-it
# CI passes IT_UP_FLAGS=--no-build to use an already loaded depot-backend:integration image
IT_UP_FLAGS ?= --build

IT_UP = $(IT_COMPOSE) up -d --wait $(IT_UP_FLAGS)

integration_up: ## start the integration test stack (postgres, mailpit, backend, fake IdP), building the image
	$(IT_UP)

integration_down: ## stop the integration test stack and remove its volumes
	$(IT_COMPOSE) down -v

integration: ## run the integration tests against a fresh stack, then tear it down (always)
	$(IT_UP); status=$$?; \
	if [ $$status -ne 0 ]; then $(IT_COMPOSE) logs; else uv run --locked pytest tests/integration/test; status=$$?; fi; \
	$(IT_COMPOSE) down -v; exit $$status

help: ## list all targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "%-18s %s\n", $$1, $$2}'
