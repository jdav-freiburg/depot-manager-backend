from collections.abc import Iterator
from typing import Protocol
from unittest.mock import AsyncMock, _Call

from fastapi import FastAPI
import pytest

from depot_server.auth import CurrentUser
from depot_server.auth.dependencies import get_current_user
from depot_server.auth.permissions import resolve_permissions


class AsUser(Protocol):
    def __call__(self, app: FastAPI, *roles: str, id: str = ..., teams: tuple[str, ...] = ...) -> CurrentUser: ...


def awaited(mock: AsyncMock) -> _Call:
    """The arguments of the last await of `mock` (fails if it was never awaited)."""
    assert mock.await_args is not None, "mock was never awaited"
    return mock.await_args


@pytest.fixture
def as_user() -> Iterator[AsUser]:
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
