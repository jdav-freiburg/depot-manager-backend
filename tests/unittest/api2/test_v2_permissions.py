from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from depot_server.api2.announcement import router as announcement_router
from depot_server.api2.item_group import router as item_group_router
from depot_server.api2.storage_location import router as storage_location_router
from depot_server.api2.tag import router as tag_router

PREFIX = "/api/v2/depot"

# (router, path, method, required-permission label, body)
CASES = [
    (announcement_router, "/announcement", "post", "announcement:edit", {}),
    (announcement_router, "/announcement/{id}", "put", "announcement:edit", {}),
    (announcement_router, "/announcement/{id}", "delete", "announcement:edit", None),
    (item_group_router, "/item_group", "post", "item_group:edit", {}),
    (item_group_router, "/item_group/{id}", "put", "item_group:edit", {}),
    (item_group_router, "/item_group/{id}", "delete", "item_group:edit", None),
    (storage_location_router, "/storage_location", "post", "storage_location:edit", {}),
    (storage_location_router, "/storage_location/{id}", "put", "storage_location:edit", {}),
    (storage_location_router, "/storage_location/{id}", "delete", "storage_location:edit", None),
    (tag_router, "/tag", "post", "tag:edit", {}),
    (tag_router, "/tag/{id}", "put", "tag:edit", {}),
    (tag_router, "/tag/{id}", "delete", "tag:edit", None),
]

READS = [
    (announcement_router, "/announcement", "/announcement"),
    (item_group_router, "/item_group", "/item_group"),
    (storage_location_router, "/storage_location", "/storage_location"),
    (tag_router, "/tag", "/tag"),
]


def _app(router, as_user, *roles, id="u1"):
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    as_user(app, *roles, id=id)
    return app


def _call(client, method, path, body):
    url = PREFIX + path.replace("{id}", str(uuid4()))
    kwargs = {} if body is None else {"json": body}
    return getattr(client, method)(url, **kwargs)


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_without_token_is_401(router, path, method, perm, body):
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_without_permission_is_403(router, path, method, perm, body, as_user):
    app = _app(router, as_user)  # no roles at all
    response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code == 403
    assert perm in response.json()["detail"]


@pytest.mark.parametrize("router,path,method,perm,body", CASES)
def test_write_with_permission_is_allowed(router, path, method, perm, body, as_user):
    app = _app(router, as_user, "manager")
    with patch("depot_server.logic.announcement.NewsRepo.create_announcement", new_callable=AsyncMock), \
         patch("depot_server.logic.announcement.NewsRepo.update_announcement", new_callable=AsyncMock), \
         patch("depot_server.logic.announcement.NewsRepo.delete_announcement", new_callable=AsyncMock), \
         patch("depot_server.logic.item_group.ItemGroupRepo.create", new_callable=AsyncMock), \
         patch("depot_server.logic.item_group.ItemGroupRepo.update_item_group", new_callable=AsyncMock), \
         patch("depot_server.logic.item_group.ItemGroupRepo.delete_by_id", new_callable=AsyncMock), \
         patch("depot_server.logic.storage_location.StorageLocationRepo.create", new_callable=AsyncMock), \
         patch("depot_server.logic.storage_location.StorageLocationRepo.get_by_id", new_callable=AsyncMock), \
         patch("depot_server.logic.storage_location.StorageLocationRepo.delete_by_id", new_callable=AsyncMock), \
         patch("depot_server.logic.tag.TagRepo.create_tag", new_callable=AsyncMock), \
         patch("depot_server.logic.tag.TagRepo.update_tag", new_callable=AsyncMock), \
         patch("depot_server.logic.tag.TagRepo.delete_tag", new_callable=AsyncMock):
        response = _call(TestClient(app, raise_server_exceptions=False), method, path, body)
    assert response.status_code not in (401, 403), response.text


@pytest.mark.parametrize("router,list_path,path", READS)
def test_reads_without_token_are_401(router, list_path, path):
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    response = TestClient(app).get(PREFIX + list_path)
    assert response.status_code == 401


@pytest.mark.parametrize("router,list_path,path", READS)
def test_reads_with_any_logged_in_user_are_allowed(router, list_path, path, as_user):
    app = _app(router, as_user)  # authenticated, no roles
    with patch("depot_server.logic.announcement.NewsRepo.get_all_announcements",
               new_callable=AsyncMock, return_value=[]), \
         patch("depot_server.logic.item_group.ItemGroupRepo.get_all", new_callable=AsyncMock, return_value=[]), \
         patch("depot_server.logic.storage_location.StorageLocationRepo.Db_type.all",
               new_callable=AsyncMock, return_value=[]), \
         patch("depot_server.logic.tag.TagRepo.get_all_tags", new_callable=AsyncMock, return_value=[]):
        response = TestClient(app, raise_server_exceptions=False).get(PREFIX + list_path)
    assert response.status_code == 200, response.text


def test_create_announcement_sets_author_to_user_id(as_user):
    app = _app(announcement_router, as_user, "manager", id="u1")
    with patch("depot_server.logic.announcement.NewsRepo.create_announcement", new_callable=AsyncMock) as mock_create:
        mock_create.side_effect = RuntimeError("stop after repo call")
        response = TestClient(app, raise_server_exceptions=False).post(
            PREFIX + "/announcement",
            json={"title": "t", "text": "x", "expires": "2030-01-01T00:00:00", "is_draft": False, "is_pinned": False},
        )
    assert response.status_code == 500
    assert mock_create.call_args.kwargs["author"] == "u1"
