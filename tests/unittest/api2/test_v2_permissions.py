from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
import pytest

from depot_server.api2.announcement import router as announcement_router
from depot_server.api2.item_group import router as item_group_router
from depot_server.api2.models.announcement import Announcement
from depot_server.api2.models.item_group import ItemGroup
from depot_server.api2.models.storage_location import StorageLocation
from depot_server.api2.models.tag import Tag
from depot_server.api2.storage_location import router as storage_location_router
from depot_server.api2.tag import router as tag_router

from .conftest import AsUser, awaited

PREFIX = "/api/v2/depot"

_ANNOUNCEMENT_BODY: dict[str, Any] = {"title": "t", "text": "x", "expires": None}
_ITEM_GROUP_BODY: dict[str, Any] = {"name": "n", "description": "d"}
_STORAGE_LOCATION_BODY: dict[str, Any] = {"name": "n", "description": "d"}
_TAG_BODY: dict[str, Any] = {"name": "n", "description": "d", "color": "#000000"}

# (router, path, method, required-permission label, valid body)
CASES: list[tuple[APIRouter, str, str, str, dict[str, Any] | None]] = [
    (announcement_router, "/announcement", "post", "announcement:edit", _ANNOUNCEMENT_BODY),
    (announcement_router, "/announcement/{id}", "put", "announcement:edit", _ANNOUNCEMENT_BODY),
    (announcement_router, "/announcement/{id}", "delete", "announcement:edit", None),
    (item_group_router, "/item_group", "post", "item_group:edit", _ITEM_GROUP_BODY),
    (item_group_router, "/item_group/{id}", "put", "item_group:edit", _ITEM_GROUP_BODY),
    (item_group_router, "/item_group/{id}", "delete", "item_group:edit", None),
    (storage_location_router, "/storage_location", "post", "storage_location:edit", _STORAGE_LOCATION_BODY),
    (storage_location_router, "/storage_location/{id}", "put", "storage_location:edit", _STORAGE_LOCATION_BODY),
    (storage_location_router, "/storage_location/{id}", "delete", "storage_location:edit", None),
    (tag_router, "/tag", "post", "tag:edit", _TAG_BODY),
    (tag_router, "/tag/{id}", "put", "tag:edit", _TAG_BODY),
    (tag_router, "/tag/{id}", "delete", "tag:edit", None),
]

READS: list[tuple[APIRouter, str, str]] = [
    (announcement_router, "/announcement", "/announcement"),
    (item_group_router, "/item_group", "/item_group"),
    (storage_location_router, "/storage_location", "/storage_location"),
    (tag_router, "/tag", "/tag"),
]

_NOW = datetime(2030, 1, 1)
# logic function (as patched through the api2 module) -> value the route returns
_RESULTS: dict[str, Any] = {
    "depot_server.api2.announcement.announcement_logic": {
        "get_announcements": [],
        "create_announcement": Announcement(id=uuid4(), author="u1", timestamp=_NOW, title="t", text="x",
                                            expires=None, is_visible=True, is_pinned=False),
        "update_announcement": Announcement(id=uuid4(), author="u1", timestamp=_NOW, title="t", text="x",
                                            expires=None, is_visible=True, is_pinned=False),
        "delete_announcement": None,
    },
    "depot_server.api2.item_group.item_group_logic": {
        "get_item_groups": [],
        "create_item_group": ItemGroup(id=uuid4(), name="n", description="d"),
        "update_item_group": ItemGroup(id=uuid4(), name="n", description="d"),
        "delete_item_group": None,
    },
    "depot_server.api2.storage_location.storage_location_logic": {
        "get_storage_locations": [],
        "create_storage_location": StorageLocation(id=uuid4(), name="n", description="d"),
        "update_storage_location": StorageLocation(id=uuid4(), name="n", description="d"),
        "delete_storage_location": None,
    },
    "depot_server.api2.tag.tag_logic": {
        "get_tags": [],
        "create_tag": Tag(id=uuid4(), name="n", description="d", color="#000000"),
        "update_tag": Tag(id=uuid4(), name="n", description="d", color="#000000"),
        "delete_tag": None,
    },
}


@pytest.fixture
def logic() -> Iterator[dict[str, AsyncMock]]:
    """Every logic function the v2 routers call, patched; maps `<module>.<function>` to its mock."""
    mocks: dict[str, AsyncMock] = {}
    with ExitStack() as stack:
        for module, functions in _RESULTS.items():
            for name, result in functions.items():
                mocks[f"{module}.{name}"] = stack.enter_context(
                    patch(f"{module}.{name}", new_callable=AsyncMock, return_value=result))
        yield mocks


def _app(router: APIRouter, as_user: AsUser, *roles: str, id: str = "u1") -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    as_user(app, *roles, id=id)
    return app


def _call(client: TestClient, method: str, path: str, body: dict[str, Any] | None) -> Any:
    url = PREFIX + path.replace("{id}", str(uuid4()))
    kwargs: dict[str, Any] = {} if body is None else {"json": body}
    return getattr(client, method)(url, **kwargs)


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_without_token_is_401(
        router: APIRouter, path: str, method: str, perm: str, body: dict[str, Any] | None,
        logic: dict[str, AsyncMock]) -> None:
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert not any(m.called for m in logic.values())


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_without_permission_is_403(
        router: APIRouter, path: str, method: str, perm: str, body: dict[str, Any] | None,
        as_user: AsUser, logic: dict[str, AsyncMock]) -> None:
    app = _app(router, as_user)  # no roles at all
    response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code == 403
    assert perm in response.json()["detail"]
    assert not any(m.called for m in logic.values())


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_with_permission_is_allowed(
        router: APIRouter, path: str, method: str, perm: str, body: dict[str, Any] | None,
        as_user: AsUser, logic: dict[str, AsyncMock]) -> None:
    app = _app(router, as_user, "manager")
    response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code == 200, response.text
    assert sum(m.called for m in logic.values()) == 1


@pytest.mark.parametrize("router,list_path,path", READS)
def test_reads_without_token_are_401(router: APIRouter, list_path: str, path: str,
                                     logic: dict[str, AsyncMock]) -> None:
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    response = TestClient(app).get(PREFIX + list_path)
    assert response.status_code == 401
    assert not any(m.called for m in logic.values())


@pytest.mark.parametrize("router,list_path,path", READS)
def test_reads_with_any_logged_in_user_are_allowed(
        router: APIRouter, list_path: str, path: str, as_user: AsUser, logic: dict[str, AsyncMock]) -> None:
    app = _app(router, as_user)  # authenticated, no roles
    response = TestClient(app, raise_server_exceptions=False).get(PREFIX + list_path)
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_create_announcement_sets_author_to_user_id(as_user: AsUser, logic: dict[str, AsyncMock]) -> None:
    app = _app(announcement_router, as_user, "manager", id="u1")
    response = TestClient(app, raise_server_exceptions=False).post(
        PREFIX + "/announcement",
        json={"title": "t", "text": "x", "expires": "2030-01-01T00:00:00", "is_visible": True, "is_pinned": False},
    )
    assert response.status_code == 200
    create = logic["depot_server.api2.announcement.announcement_logic.create_announcement"]
    assert awaited(create).args[0] == "u1"
