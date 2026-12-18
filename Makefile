# Makefile for running the JDAV Backend

.PHONY: run run_auth db test help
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

help: ## list all targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "%-10s %s\n", $$1, $$2}'
