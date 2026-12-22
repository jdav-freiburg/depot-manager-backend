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

3. Run `uv run uvicorn depot_server.devtools.app:app --reload` (or `make run`) for a dev server.

- Dev entry point simulates the logged-in user: admin by default
- `X-Dev-Roles: handout,...` request header switches roles per request
- `DEPOT_DEV_ROLES` / `DEPOT_DEV_TEAMS` (comma-separated) env vars set the defaults
- `uvicorn depot_server.api:app` runs with real auth; `depot_server.devtools` is not in the wheel / image
- `make run_auth` (same as `uvicorn depot_server.api:app`) fails at startup unless the directory is configured:
  - `API_CONFIG_DIRECTORY_TYPE=authentik`
  - `API_CONFIG_DIRECTORY_AUTHENTIK_BASE_URL=<authentik url>`
  - `API_CONFIG_DIRECTORY_AUTHENTIK_TOKEN=<service account token>`
  - plus the `API_CONFIG_OAUTH2_*` settings of your IdP
- Packaged default is `debug: false`; `directory.type: memory` only works via the dev entry point
- VSCode: `API no auth` target launches the dev entry point

You can also use `make` to run some targets.
The most simple one is `make run` which starts the backend with simulated auth.
Run the unittests with `make test`.
To see all make targets run `make help`

## Unit tests

- Run with `uv run pytest` or `make test`; pytest `testpaths` limits collection to `tests/unittest`, no stack needed.
- Layout: `tests/unittest/<path as in src/depot_server>/test_<module>.py`.
- Shared fixtures live in `tests/unittest/conftest.py` (`tortoise_db`).

## Integration tests

Integration tests run the real backend image against real services (Postgres, Mailpit as SMTP catcher, a fake OIDC IdP)
started with docker compose (`tests/integration/docker-compose.yaml`).

- `make integration` builds and starts the stack, runs the tests, and tears it down again.
- While working on tests, keep the stack running: `make integration_up`, then
  `uv run pytest tests/integration/test` repeatedly, then `make integration_down`.
  Rebuild with `make integration_up` after changing backend code.
- To test an existing `depot-backend:integration` image without rebuilding it (as CI does):
  `make integration_up IT_UP_FLAGS=--no-build`.

Layout:
- `tests/integration/test/`: the test cases.
- Backend config: packaged `src/depot_server/config.yaml` plus `API_CONFIG_*` env overrides in
  `tests/integration/docker-compose.yaml` (`x-backend-env` anchor).
- A new required setting needs a compose env entry only if its default is wrong for the stack;
  `tests/unittest/integration_support/test_compose_config.py` guards that the env yields a valid `Config`.
- Fake IdP (`tests/integration/fake_idp/`): serves `/.well-known/openid-configuration`, `/jwks`,
  `POST /test/token`; issuer `http://fake-idp:8080`, audience `depot-it`.
- `tests/integration/artifacts/tokens.py`: `mint(sub, roles, teams, **overrides)`.
- `tests/integration/conftest.py` fixtures: `api` (v2 client, admin token), `api_as(roles=..., sub=..., version="v1"|"v2", **claims)`, `anon(version=...)`, `db` (asyncpg connection), `mailbox` (caught mails); all tables are truncated before every test.
- `tests/integration/artifacts/`: helpers for checking side effects. Add a module and a fixture there
  for new channels (e.g. celery results, files).

Published ports: backend `58000`, Postgres `55432`, Mailpit UI/API `58025` (open http://localhost:58025 to see
sent mails), fake IdP `58080`. Override the URLs the tests use with `IT_API_URL`, `IT_DB_DSN`, `IT_MAILPIT_URL`,
`IT_FAKE_IDP_URL`.

## Altering the data model

## Versioning
This project uses semantic versioning as defined [here](https://semver.org/).
To bump the version, either edit the version in `pyproject.toml` or use 
`uv version --bump <major, minor, patch>`

## Deployment server

Use a ASGI server and run the `depot_server.api:app` module.

### Docker
- Docker files live in `docker/`; build context is the repo root.
- Manual compose use: `docker compose -f docker/docker-compose.yaml up`.
- The image entrypoint (`docker/docker-entrypoint.sh`) runs `tortoise -c depot_server.config.TORTOISE_ORM migrate` on every start, then the `CMD`.
- If the migration fails, the container exits with its error code and the server does not start.
- `DEPOT_MIGRATE_ON_START=false` skips the migration (only the exact value `false`), e.g. for worker containers.
- Production compose keeps the sqlite v2 database on the `db` volume at `/data/db`; assets are on `/data/assets`.
- Healthcheck: `curl -fsS http://127.0.0.1/api/v1/depot/version`.
- Compose also runs `redis` (broker), `worker` (`celery -A depot_server.worker worker`) and `beat` (scheduler, exactly one instance).
- Broker config: `API_CONFIG_CELERY_BROKER_URL=redis://redis:6379/0`; needed by backend, worker and beat (the backend enqueues previews).
- Only the API migrates; worker and beat set `DEPOT_MIGRATE_ON_START=false` and wait for the healthy backend.
- Backend and worker share the `assets` volume (and the sqlite `db` volume in production compose).

### Todo
- [ ] add meta to each model, to keep table name disconnected from model name,
        see [here](https://tortoise.github.io/models.html#the-meta-class)
- [ ] Add validators
- [ ] same formatting everywhere
- [ ] history model
- [ ] define useful indices, see above link