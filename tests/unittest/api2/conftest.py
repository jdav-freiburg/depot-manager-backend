import pytest
from fastapi import FastAPI

from depot_server.auth import CurrentUser
from depot_server.auth.dependencies import get_current_user
from depot_server.auth.permissions import resolve_permissions


@pytest.fixture
def as_user():
    """Authenticate requests to ``app`` as a user with the given roles (overrides get_current_user)."""
    apps: list[FastAPI] = []

    def _as_user(app: FastAPI, *roles: str, id: str = "u1", teams: tuple[str, ...] = ()) -> CurrentUser:
        user = CurrentUser(
            id=id,
            roles=tuple(roles),
            teams=tuple(teams),
            permissions=resolve_permissions(roles),
        )
        app.dependency_overrides[get_current_user] = lambda: user
        apps.append(app)
        return user

    yield _as_user

    for app in apps:
        app.dependency_overrides.pop(get_current_user, None)


# Asset fixtures (tmp storage, seeded catalog, items) are shared with the asset logic tests.
from ..assets.conftest import assets_cfg, make_item, seeded  # noqa: E402,F401
