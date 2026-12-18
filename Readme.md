<a href="https://github.com/jdav-freiburg/depot-manager-backend/actions/workflows/publish_docker.yml">
    <img src="https://github.com/jdav-freiburg/depot-manager-backend/actions/workflows/publish_docker.yml/badge.svg" />
</a>
<img src="https://img.shields.io/github/license/jdav-freiburg/depot-manager-backend.svg" alt="License" />

# Server for Depot Manager

This is the backend for [depot-manager-frontend](https://github.com/jdav-freiburg/depot-manager-frontend/tree/develop).
See [depot-manager-frontend](https://github.com/jdav-freiburg/depot-manager-frontend/tree/develop) for more documentation.

## Development server and developing
1. Install [UV](https://docs.astral.sh/uv/getting-started/installation/).
2. Install all dependencies + development dependencies: `uv sync --locked`

3. Run `uv run uvicorn depot_server.api:app` for a dev server.

> [!INFO]  
> Run with `NO_AUTH=1` environment variable to turn off the authentication logic

If you're using VSCode, run the `API no auth` target for local development and 
disabled authentication logic.

You can also use `make` to run some targets.
The most simple one is `make run` which starts the backend unauthenticated.
Run the unittests with `make test`.
To see all make targets run `make help`

## Integration tests

Integration tests run the real backend image against real services (Postgres, Mailpit as SMTP catcher)
started with docker compose (`tests/integration/docker-compose.yaml`).

- `make integration` builds and starts the stack, runs the tests, and tears it down again.
- While working on tests, keep the stack running: `make integration_up`, then
  `uv run pytest tests/integration/test` repeatedly, then `make integration_down`.
  Rebuild with `make integration_up` after changing backend code.
- To test an existing `depot-backend:integration` image without rebuilding it (as CI does):
  `make integration_up IT_UP_FLAGS=--no-build`.

Layout:
- `tests/integration/test/`: the test cases.
- `tests/integration/config.yaml`: the complete backend config for the stack (Postgres, Mailpit), mounted
  via `API_CONFIG_FILE`. It replaces `src/depot_server/config.yaml` entirely, so new required settings
  must be added to both files.
- `tests/integration/conftest.py`: fixtures `api` (httpx client for `/api/v2/depot`), `db` (asyncpg
  connection), `mailbox` (caught mails). All tables are truncated before every test.
- `tests/integration/artifacts/`: helpers for checking side effects. Add a module and a fixture there
  for new channels (e.g. celery results, files).

Published ports: backend `58000`, Postgres `55432`, Mailpit UI/API `58025` (open http://localhost:58025 to see
sent mails). Override the URLs the tests use with `IT_API_URL`, `IT_DB_DSN`, `IT_MAILPIT_URL`.

## Altering the data model

## Versioning
This project uses semantic versioning as defined [here](https://semver.org/).
To bump the version, either edit the version in `pyproject.toml` or use 
`uv version --bump <major, minor, patch>`

## Deployment server

Use a ASGI server and run the `depot_server.api:app` module.

### Todo
- [ ] add meta to each model, to keep table name disconnected from model name,
        see [here](https://tortoise.github.io/models.html#the-meta-class)
- [ ] Add validators
- [ ] same formatting everywhere
- [ ] history model
- [ ] define useful indices, see above link