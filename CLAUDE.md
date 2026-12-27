# CLAUDE.md – depot-server (backend)

FastAPI backend for the JDAV equipment depot. Python ≥ 3.12 (CI runs 3.13), managed with `uv`, Tortoise ORM on Postgres (prod) or SQLite (local dev, tests).

## Commands

- `uv sync --locked`: install runtime + dev dependencies
- `make test`: all unit tests (= `uv run --locked pytest tests/unittest`, includes the `slow`-marked packaging tests); no docker needed
- `uv run --locked pytest tests/unittest/api2/test_tag.py::test_name -q`: a single test
- `uv run --locked mypy <files>` and `uv run --locked flake8 <files>`: type check and lint the files you touched
- `make run`: legacy dev server with simulated auth (see "Local dev server")
- `make integration`: integration tests against the docker stack
- `make help`: all make targets

## Git and workspace

- When asked to commit: propose a grouping into small, feature-scoped commits first, then commit after the user agrees.
- `docs/superpowers/` (specs, plans) never goes into a commit.
- Local files in the repo root are not part of the code: `devdepot.sqlite`, `playground.py`, `playground.sqlite`, `*.gz`, `build/`, `dist/`. Don't edit, stage or commit them.

## Where new code goes

- New features go into the v2 stack: `api2/` → `logic/` → `db2/`.
- `api/` + `db/` (v1, MongoDB/motor) are legacy: fix bugs there, never build new features on them.
  - Exception: `api/__init__.py` registers all routers, including v2 ones under `v2_prefix` (`/api/v2/depot`).
- Shared infrastructure: `auth/` (permissions, `get_current_user`, `require(...)`), `config/`, `mail/`, `worker/` (Celery).
- Permissions and roles: `auth/permissions.py`; ownership checks: `auth/ownership.py`.

## Three-layer architecture

```
api2/          API layer      routes, request/response models, HTTP status mapping, auth dependencies
  ↓ calls
logic/         business layer use cases, validation, rules, ORM → API model conversion, domain errors
  ↓ calls
db2/repository data layer     the only way to read/write the database
db2/models     Tortoise ORM models (used by repository and logic only)
```

- Dependencies point downward only. A layer never imports from a layer above it.
- **API layer (`src/depot_server/api2/`)**
  - Imports only `logic`, its own `api2/models`, `auth`, `config`.
  - No imports from `depot_server.db2` (no repositories, no ORM models, no `ItemNotFound`, no enums).
  - Routes stay thin: parse input → call a logic function/service → return an `api2.models` object.
  - Maps logic-layer errors to HTTP codes (pattern: `_ERROR_STATUS` dict + custom `APIRoute` in `api2/asset.py`).
  - Request/response models are pydantic models in `api2/models/<feature>.py`: `<Name>Pending` for input, `<Name>` (with `id`) for output.
  - Every route is guarded by `Depends(get_current_user)` or `Depends(require(Permission.X))`; `tests/unittest/api/test_route_coverage.py` enforces this.
- **Business layer (`src/depot_server/logic/`)**
  - One module per feature (`logic/<feature>.py`), or a package for larger features (`logic/assets/`: `service.py`, `errors.py`, …).
  - Talks to the database only through repositories, never via `Model.filter(...)` / `Model.get(...)` directly.
  - Converts ORM objects into API models (`<feature>_from_orm(...)`, see `logic/item_group.py`) so the API never sees ORM objects.
  - Raises domain errors from its own errors module (base class per feature, e.g. `AssetError` in `logic/assets/errors.py`), never `HTTPException`.
- **Data layer (`src/depot_server/db2/`)**
  - `db2/models/<area>/<model>.py`: Tortoise models, exported via `db2/models/__init__.py`.
  - `db2/repository/<area>/repo_<model>.py`: one repository class per model, `class <Model>Repo(BaseRepo)` with `Db_type = <Model>`.
  - `BaseRepo` (`db2/repository/base.py`) gives `create`, `get_all`, `get_by_id`, `save`, `delete_by_id`; add model-specific queries as `@classmethod async def` on the repo.
  - Repositories contain queries only, no business rules.
  - Missing rows: `get_*` returns `None`; update/delete of a missing row raises `ItemNotFound`.
- **Existing violations**: several `api2/` modules (e.g. `tag.py`, `item_group.py`, `asset.py`) and `api2/models` still import from `db2`.
  - Don't copy that pattern into new code.
  - When touching such a module for a feature, offer to move its db access behind `logic/`; don't refactor unrelated modules unasked.

## Migrations (v2)

- Every change to a `db2/models` model needs a migration in `db2/migrations/NNNN_<name>.py`, numbered sequentially (next free number).
- Generate it: `uv run --locked tortoise -c depot_server.config.TORTOISE_ORM makemigrations` (apps config in `pyproject.toml` `[tool.tortoise]`), then rename the file to the `NNNN_<name>.py` pattern if needed.
- Read the generated file. Tortoise can't alter column types by itself: write a custom operation for that, as `AlterUserIdField` in `0005_asset_server.py` does for Postgres.
- Migrations run on container start (`docker/docker-entrypoint.sh`: `tortoise … migrate`); a failing migration stops the server.
- Must work on both SQLite and Postgres; the integration tests run them against Postgres.
- `migrate` in `[project.scripts]` (`depot_server.db.migrate`) is the v1 MongoDB migration runner, not the v2 one.

## Local dev server

- `make run`: `depot_server.devtools.app` with hot reload; simulates the logged-in user (admin by default).
  - `X-Dev-Roles: handout,...` request header switches roles per request.
  - `DEPOT_DEV_ROLES` / `DEPOT_DEV_TEAMS` (comma-separated) set the defaults.
  - One app serves both APIs (`/api/v1/depot`, `/api/v2/depot`); `make run` starts MongoDB in docker for v1, v2 uses the local SQLite file `devdepot.sqlite` (`src/depot_server/config.yaml` → `db`).
  - The app doesn't apply migrations on start (only the docker entrypoint does). Before the first run and after pulling new migrations: `uv run --locked tortoise -c depot_server.config.TORTOISE_ORM migrate`.
- `make run_auth`: `depot_server.api:app` with real auth; fails at startup without `API_CONFIG_DIRECTORY_TYPE=authentik`, `API_CONFIG_DIRECTORY_AUTHENTIK_BASE_URL`, `API_CONFIG_DIRECTORY_AUTHENTIK_TOKEN`.
- Config: `src/depot_server/config.yaml`, each key overridable via `API_CONFIG_<SECTION>_<KEY>` env vars.
- `depot_server.devtools` is not in the wheel or image: production code must never import it.
- Example API requests: `.bruno/`.

## Type annotations and style

- Annotate every parameter and return value (`-> None` included) and class attributes, in `src/` and in new test code.
- Modern syntax: `list[str]`, `X | None`, `collections.abc` types; no bare `Any` where a concrete type or `TypeVar` works; `# type: ignore` only with an error code and reason.
- f-strings for string interpolation.
- Flake8 with max line length 120 (`setup.cfg`).
- Neither mypy nor flake8 runs in CI yet and the repo isn't clean. Run both on the files you touched; they must not add new errors.

## Dependencies and tooling

- No new libraries (runtime or dev dependencies in `pyproject.toml`) and no new tools (linters, formatters, CI actions, services) without the user's explicit confirmation.
- If one would help: ask the user, naming the library/tool and why; wait for a yes before adding it.
- Until confirmed, solve the task with what is already in `pyproject.toml` / `uv.lock`.
- Tool configuration goes into `pyproject.toml` (`[tool.<name>]`), not into tool-specific files (`setup.cfg`, `.flake8`, `mypy.ini`, `pytest.ini`, …). Only exception: `uv.lock`.
  - If a tool can't read `pyproject.toml`: ask the user before adding a separate config file for it.

## Testing

- Write the failing test first, run it and see it fail, then implement.
- Every change in `logic/`, `db2/` or `api2/` gets unit tests.
- If the change adds a route, a permission, a migration, or a side effect (mail, file storage, Celery task, real auth tokens): also offer the user integration tests.

### Unit tests – `tests/unittest/`

- Location by source package:
  - `api2/<module>.py` → `tests/unittest/api2/test_<module>.py`
  - `db2/...` → `tests/unittest/db/test_<model>.py` (e.g. `repo_tag.py` → `db/test_tag.py`)
  - `logic/<feature>/...` → `tests/unittest/<feature>/test_<module>.py` (e.g. `logic/assets/service.py` → `assets/test_service.py`)
  - `auth/`, `config/`, `mail/`, `worker/`, `devtools/` → same-named dir under `tests/unittest/`
  - `logic/<feature>.py` (single module) → next to the closest existing test of that feature; if none, a new `tests/unittest/<feature>/` dir.
- New directories need an `__init__.py`.
- Fixtures:
  - `tortoise_db` (`tests/unittest/conftest.py`): in-memory SQLite with the full schema; use it for repository and logic tests.
  - `no_broker` (autouse): Celery `send_task` is a no-op.
  - `as_user(app, *roles, id=..., teams=...)` (`tests/unittest/api2/conftest.py`): overrides `get_current_user` for a test app.
  - Feature fixtures/factories go into a `conftest.py` in the feature's test dir (see `tests/unittest/assets/conftest.py`: `seeded`, `make_item`, `manager`, `member`).
- Async tests: `@pytest.mark.asyncio` + `async def`, async fixtures with `@pytest_asyncio.fixture`.
- Per layer:
  - **Repository**: real queries against `tortoise_db`, no mocks.
  - **Logic**: against `tortoise_db` with real repositories; mock only external things (storage, mail, clock).
  - **API**: build a minimal app (`app = FastAPI(); app.include_router(router)`), authenticate via `as_user`, call it with `fastapi.testclient.TestClient`. Mock the logic layer with `unittest.mock.patch("depot_server.api2.<module>.<name>", new_callable=AsyncMock)`. Cover status codes, error mapping and permissions (403 for missing permission).
- Use `pytest.mark.parametrize` for input variations (see validator tests in `tests/unittest/api2/test_tag.py`).

### Integration tests – `tests/integration/`

- Run the real backend docker image against Postgres, Redis, Mailpit, worker/beat and a fake OIDC IdP (`tests/integration/docker-compose.yaml`).
- Test cases go into `tests/integration/test/test_<feature>.py`.
- Run:
  - `make integration`: build stack, run tests, tear down.
  - While developing: `make integration_up`, then `uv run --locked pytest tests/integration/test` repeatedly, then `make integration_down`. Rerun `make integration_up` after changing backend code (rebuilds the image).
- Tests are plain synchronous functions using `httpx` clients from fixtures (`tests/integration/conftest.py`):
  - `api`: v2 client with admin token
  - `api_as(roles=[...], sub=..., version="v1"|"v2", **claims)`: client with a minted token
  - `anon(version=...)`: client without token
  - `db`: asyncpg connection to verify persisted rows (test must be `@pytest.mark.asyncio async def`)
  - `mailbox`: mails caught by Mailpit
- All tables are truncated before each test (except migrations and the asset catalog, see `artifacts/database.py`).
- Assert on HTTP behaviour (`assert resp.status_code == 201, resp.text`) and on side effects (rows, mails, files).
- Helpers for new side-effect channels go into `tests/integration/artifacts/<channel>.py` plus a fixture in `conftest.py`.
- New required config with a wrong default for the stack → add an `API_CONFIG_*` entry to the `x-backend-env` anchor in the compose file.

## CI

- CI (`.github/workflows/tests.yml`) only calls make targets, so every check runs locally with the same command.
- New CI check: add a `Makefile` target first (`## description` comment, listed in `.PHONY`), run tools via `uv run --locked ...`, then call `make <target>` from the workflow. No check logic only in the workflow YAML.

## Typical workflow for a new v2 feature

1. Model in `db2/models/...` + export in `__init__.py` + migration (see "Migrations").
2. Repository `db2/repository/.../repo_<model>.py` + repository unit tests.
3. Logic in `logic/<feature>.py` (rules, errors, ORM → API conversion) + logic unit tests.
4. API models in `api2/models/<feature>.py`, router in `api2/<feature>.py`, registered in `api/__init__.py` under `v2_prefix` + API unit tests.
5. New permissions in `auth/permissions.py`.
6. Offer integration tests for the feature.
7. `make test`; mypy and flake8 on touched files.
8. Document the change in the docs repo (see "Documentation").

## Documentation

- All project documentation lives in the docs repo [jdav-freiburg/depot](https://github.com/jdav-freiburg/depot); local clone: `../jdav-depot-docs`. If it isn't there, ask the user for the path.
- Read the docs repo's `CLAUDE.md` before writing docs: it defines the three audiences (`docs/user/`, `docs/admin/`, `docs/development/`), which page each kind of change goes to, and the writing style.
- Document every new feature, every changed behaviour, and every quirk (non-obvious behaviour, workarounds, limitations, surprising defaults, operational pitfalls).
- If the change touches routes, API models or permissions: also note the impact on `jdav-depot-frontend` in the docs.
- Write the docs alongside the code change, run `pnpm build` in the docs repo, and tell the user which pages you added or changed.
- Reviewers treat missing or outdated docs like failing tests.
- Code comments and docstrings explain the code; they don't replace the docs repo.
