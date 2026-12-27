from datetime import datetime
from unittest.mock import AsyncMock, patch, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from depot_server.api2.models.storage_location import StorageLocation
from depot_server.api2.storage_location import router


@pytest.fixture
def client(as_user):
    app = FastAPI()
    app.include_router(router)
    as_user(app, "admin")
    return TestClient(app)


def test_get_storage_locations_calls_repo(client):
    loc_id = uuid4()
    mock_db_loc = MagicMock()
    mock_db_loc.pk = loc_id
    mock_db_loc.name = "Loc A"
    mock_db_loc.description = "Desc A"
    mock_db_loc.map_asset_id = None
    mock_db_loc.is_ausgabepflichtig = False

    model_loc = StorageLocation(id=loc_id, name="Loc A", description="Desc A", map_item=None,
                                is_subject_to_issuance=False)

    with patch("depot_server.logic.storage_location.StorageLocationRepo.Db_type.all",
               new_callable=AsyncMock) as mock_all:
        with patch("depot_server.logic.storage_location.storage_location_from_orm") as mock_from_orm:
            mock_all.return_value = [mock_db_loc]
            mock_from_orm.return_value = model_loc

            response = client.get("/storage_location")

            mock_all.assert_called_once()
            assert response.status_code == 200
            data = response.json()
            assert len(data) == 1
            assert data[0]["id"] == str(loc_id)
            assert data[0]["name"] == "Loc A"


def test_get_storage_location_by_id_calls_repo(client):
    loc_id = uuid4()
    mock_db_loc = MagicMock()
    mock_db_loc.pk = loc_id
    mock_db_loc.name = "Loc B"
    mock_db_loc.description = "Desc B"
    mock_db_loc.map_asset_id = None
    mock_db_loc.is_ausgabepflichtig = True

    model_loc = StorageLocation(id=loc_id, name="Loc B", description="Desc B", map_item=None,
                                is_subject_to_issuance=True)

    with patch("depot_server.logic.storage_location.StorageLocationRepo.get_by_id", new_callable=AsyncMock) as mock_get:
        with patch("depot_server.logic.storage_location.storage_location_from_orm") as mock_from_orm:
            mock_get.return_value = mock_db_loc
            mock_from_orm.return_value = model_loc

            response = client.get(f"/storage_location/{loc_id}")

            mock_get.assert_called_once_with(loc_id)
            assert response.status_code == 200
            data = response.json()
            assert data["id"] == str(loc_id)
            assert data["is_subject_to_issuance"] is True


def test_get_storage_location_not_found(client):
    loc_id = uuid4()
    with patch("depot_server.logic.storage_location.StorageLocationRepo.get_by_id", new_callable=AsyncMock) as mock_get:
        mock_get.return_value = None
        response = client.get(f"/storage_location/{loc_id}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Storage location not found"


def test_create_storage_location_calls_repo(client):
    loc_id = uuid4()
    now = datetime.now()

    mock_db_loc = MagicMock()
    mock_db_loc.pk = loc_id
    mock_db_loc.name = "New Loc"
    mock_db_loc.description = "New Desc"
    mock_db_loc.map_asset_id = None
    mock_db_loc.is_ausgabepflichtig = False

    model_loc = StorageLocation(id=loc_id, name="New Loc", description="New Desc", map_item=None,
                                is_subject_to_issuance=False)

    with patch("depot_server.logic.storage_location.StorageLocationRepo.create", new_callable=AsyncMock) as mock_create:
        with patch("depot_server.logic.storage_location.storage_location_from_orm") as mock_from_orm:
            mock_create.return_value = mock_db_loc
            mock_from_orm.return_value = model_loc

            payload = {"name": "New Loc", "description": "New Desc", "map_item": None, "is_subject_to_issuance": False}
            response = client.post("/storage_location", json=payload)

            mock_create.assert_called_once()
            call_kwargs = mock_create.call_args[1]
            assert call_kwargs["name"] == "New Loc"
            assert call_kwargs["description"] == "New Desc"
            # map_item omitted because None

            assert response.status_code == 200


def test_update_storage_location_calls_repo_and_saves(client):
    loc_id = uuid4()
    mock_db_loc = MagicMock()
    mock_db_loc.pk = loc_id
    mock_db_loc.name = "Existing"
    mock_db_loc.description = "Old"
    mock_db_loc.map_asset_id = None
    mock_db_loc.is_ausgabepflichtig = False

    model_loc = StorageLocation(id=loc_id, name="Updated", description="Updated Desc", map_item=None,
                                is_subject_to_issuance=True)

    with patch("depot_server.logic.storage_location.StorageLocationRepo.get_by_id", new_callable=AsyncMock) as mock_get:
        with patch("depot_server.logic.storage_location.StorageLocationRepo.save", new_callable=AsyncMock) as mock_save:
            with patch("depot_server.logic.storage_location.storage_location_from_orm") as mock_from_orm:
                mock_get.return_value = mock_db_loc
                mock_from_orm.return_value = model_loc

                payload = {"name": "Updated", "description": "Updated Desc", "map_item": None,
                           "is_subject_to_issuance": True}
                response = client.put(f"/storage_location/{loc_id}", json=payload)

                # router fetch + re-read of the current map inside lifecycle.set_location_map
                assert [c.args for c in mock_get.call_args_list] == [(loc_id,), (loc_id,)]
                # ensure attributes were set on the db object
                assert mock_db_loc.name == "Updated"
                assert mock_db_loc.description == "Updated Desc"
                assert mock_db_loc.is_ausgabepflichtig is True
                mock_save.assert_called_once_with(mock_db_loc)

                assert response.status_code == 200


def test_delete_storage_location_calls_repo(client):
    loc_id = uuid4()
    with patch("depot_server.logic.storage_location.StorageLocationRepo.delete_by_id",
               new_callable=AsyncMock) as mock_delete, \
            patch("depot_server.logic.storage_location.StorageLocationRepo.get_by_id",
                  new_callable=AsyncMock) as mock_get, \
            patch("depot_server.logic.storage_location.lifecycle.set_location_map",
                  new_callable=AsyncMock) as mock_release:
        response = client.delete(f"/storage_location/{loc_id}")
        mock_release.assert_called_once_with(mock_get.return_value, None)
        mock_delete.assert_called_once_with(loc_id)
        assert response.status_code == 200


# ---- map asset handling (real sqlite DB, asset lifecycle) ----

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402

from depot_server.api2.asset import get_asset_service, get_storage, router as asset_router  # noqa: E402
from depot_server.logic.assets.service import AssetService  # noqa: E402
from depot_server.logic.assets.storage import LocalStorage  # noqa: E402

PDF = b"%PDF-1.4\nmap\n%%EOF"


@pytest_asyncio.fixture
async def maps(as_user, seeded):
    """Client + helpers on a storage-location app and an asset app sharing the test DB."""
    storage = LocalStorage(seeded.storage_path)
    service = AssetService(storage, seeded)
    app = FastAPI()
    app.include_router(router)
    app.include_router(asset_router)
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_asset_service] = lambda: service
    as_user(app, "manager")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _asset(c, visibility="member", data=PDF):
    r = await c.post("/asset", files={"file": ("m.pdf", data, "application/pdf")},
                     data={"asset_type": "map", "visibility": visibility})
    return r.json()["id"]


def _loc(map_item=None):
    return {"name": "Loc", "description": "d", "map_item": map_item, "is_subject_to_issuance": False}


@pytest.mark.asyncio
async def test_storage_location_map_internal_asset_400(maps):
    internal = await _asset(maps, "internal")
    loc = (await maps.post("/storage_location", json=_loc())).json()
    assert (await maps.put(f"/storage_location/{loc['id']}", json=_loc(internal))).status_code == 400
    assert (await maps.put(f"/storage_location/{loc['id']}", json=_loc(str(uuid4())))).status_code == 400
    assert (await maps.post("/storage_location", json=_loc(internal))).status_code == 400
    assert len((await maps.get("/storage_location")).json()) == 1  # failed create leaves no row


@pytest.mark.asyncio
async def test_storage_location_map_counts_as_reference(maps):
    a = await _asset(maps)
    created = await maps.post("/storage_location", json=_loc(a))
    assert created.status_code == 200 and created.json()["map_item"] == a
    assert (await maps.get(f"/asset/{a}/info")).json()["reference_count"] == 1


@pytest.mark.asyncio
async def test_storage_location_change_releases_old_map(maps):
    old, new = await _asset(maps), await _asset(maps, data=PDF + b"2")
    loc = (await maps.post("/storage_location", json=_loc(old))).json()
    r = await maps.put(f"/storage_location/{loc['id']}", json=_loc(new))
    assert r.status_code == 200 and r.json()["map_item"] == new
    assert (await maps.get(f"/asset/{old}/info")).status_code == 404  # unreferenced -> binned
    assert (await maps.get(f"/asset/{new}/info")).json()["reference_count"] == 1


@pytest.mark.asyncio
async def test_storage_location_delete_releases_map(maps):
    a = await _asset(maps)
    loc = (await maps.post("/storage_location", json=_loc(a))).json()
    assert (await maps.delete(f"/storage_location/{loc['id']}")).status_code == 200
    assert (await maps.get(f"/asset/{a}/info")).status_code == 404


@pytest.mark.asyncio
async def test_create_stores_is_subject_to_issuance(maps):
    created = await maps.post("/storage_location", json={**_loc(), "is_subject_to_issuance": True})
    assert created.status_code == 200 and created.json()["is_subject_to_issuance"] is True
    stored = await maps.get(f"/storage_location/{created.json()['id']}")
    assert stored.json()["is_subject_to_issuance"] is True


@pytest.mark.asyncio
async def test_create_with_invalid_map_never_creates_row(maps):
    with patch("depot_server.logic.storage_location.StorageLocationRepo.create", new_callable=AsyncMock) as create:
        assert (await maps.post("/storage_location", json=_loc(str(uuid4())))).status_code == 400
        create.assert_not_called()
