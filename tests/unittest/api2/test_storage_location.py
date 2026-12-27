from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from depot_server.api2.models.storage_location import StorageLocation, StorageLocationPending
from depot_server.api2.storage_location import router
from depot_server.logic.assets.errors import InvalidAssetRequest
from depot_server.logic.errors import EntityNotFound

from .conftest import AsUser, awaited

LOGIC = "depot_server.api2.storage_location.storage_location_logic"


@pytest.fixture
def client(as_user: AsUser) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    as_user(app, "admin")
    return TestClient(app)


def _location(loc_id: UUID | None = None, **overrides: object) -> StorageLocation:
    values: dict[str, object] = {"id": loc_id or uuid4(), "name": "Loc A", "description": "Desc A",
                                 "map_item": None, "is_subject_to_issuance": False}
    values.update(overrides)
    return StorageLocation(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {"name": "Loc", "description": "d", "map_item": None,
                                  "is_subject_to_issuance": False}
    payload.update(overrides)
    return payload


def test_get_storage_locations_returns_logic_result(client: TestClient) -> None:
    loc = _location()
    with patch(f"{LOGIC}.get_storage_locations", new_callable=AsyncMock, return_value=[loc]) as get_all:
        response = client.get("/storage_location")

    get_all.assert_awaited_once_with()
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == str(loc.id)
    assert data[0]["name"] == "Loc A"


def test_get_storage_location_passes_id_and_serialises_map(client: TestClient) -> None:
    map_id = uuid4()
    loc = _location(name="Loc B", map_item=map_id, is_subject_to_issuance=True)
    with patch(f"{LOGIC}.get_storage_location", new_callable=AsyncMock, return_value=loc) as get_one:
        response = client.get(f"/storage_location/{loc.id}")

    get_one.assert_awaited_once_with(loc.id)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(loc.id)
    assert data["is_subject_to_issuance"] is True
    assert data["map_item"] == str(map_id)


def test_get_storage_location_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.get_storage_location", new_callable=AsyncMock,
               side_effect=EntityNotFound("Storage location not found")):
        response = client.get(f"/storage_location/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Storage location not found"}


def test_create_storage_location_passes_payload_to_logic(client: TestClient) -> None:
    map_id = uuid4()
    created = _location(name="New Loc", map_item=map_id, is_subject_to_issuance=True)
    payload = _payload(name="New Loc", map_item=str(map_id), is_subject_to_issuance=True)
    with patch(f"{LOGIC}.create_storage_location", new_callable=AsyncMock, return_value=created) as create:
        response = client.post("/storage_location", json=payload)

    create.assert_awaited_once_with(
        StorageLocationPending(name="New Loc", description="d", map_item=map_id, is_subject_to_issuance=True))
    assert response.status_code == 200
    assert response.json()["map_item"] == str(map_id)


def test_create_storage_location_defaults(client: TestClient) -> None:
    with patch(f"{LOGIC}.create_storage_location", new_callable=AsyncMock, return_value=_location()) as create:
        assert client.post("/storage_location", json={"name": "n", "description": "d"}).status_code == 200

    sent: StorageLocationPending = awaited(create).args[0]
    assert sent.map_item is None and sent.is_subject_to_issuance is False


@pytest.mark.parametrize("payload", [{}, {"name": "n"}, _payload(map_item="not-a-uuid")])
def test_create_storage_location_with_invalid_body_is_422(client: TestClient, payload: dict[str, object]) -> None:
    with patch(f"{LOGIC}.create_storage_location", new_callable=AsyncMock) as create:
        assert client.post("/storage_location", json=payload).status_code == 422
    create.assert_not_called()


def test_create_storage_location_invalid_map_maps_to_400(client: TestClient) -> None:
    error = InvalidAssetRequest("map asset must have visibility member")
    with patch(f"{LOGIC}.create_storage_location", new_callable=AsyncMock, side_effect=error):
        response = client.post("/storage_location", json=_payload(map_item=str(uuid4())))

    assert response.status_code == 400
    assert response.json() == {"detail": "map asset must have visibility member"}


def test_update_storage_location_passes_id_and_payload(client: TestClient) -> None:
    loc_id = uuid4()
    updated = _location(loc_id, name="Updated", description="Updated Desc", is_subject_to_issuance=True)
    payload = _payload(name="Updated", description="Updated Desc", is_subject_to_issuance=True)
    with patch(f"{LOGIC}.update_storage_location", new_callable=AsyncMock, return_value=updated) as update:
        response = client.put(f"/storage_location/{loc_id}", json=payload)

    update.assert_awaited_once_with(
        loc_id, StorageLocationPending(name="Updated", description="Updated Desc", is_subject_to_issuance=True))
    assert response.status_code == 200
    assert response.json()["name"] == "Updated"


@pytest.mark.parametrize("error,status", [
    (EntityNotFound("Storage location not found"), 404),
    (InvalidAssetRequest("map asset does not exist"), 400),
])
def test_update_storage_location_errors_map_to_http(client: TestClient, error: Exception, status: int) -> None:
    with patch(f"{LOGIC}.update_storage_location", new_callable=AsyncMock, side_effect=error):
        response = client.put(f"/storage_location/{uuid4()}", json=_payload())

    assert response.status_code == status
    assert response.json() == {"detail": str(error)}


def test_delete_storage_location_passes_id_to_logic(client: TestClient) -> None:
    loc_id = uuid4()
    with patch(f"{LOGIC}.delete_storage_location", new_callable=AsyncMock, return_value=None) as delete:
        response = client.delete(f"/storage_location/{loc_id}")

    delete.assert_awaited_once_with(loc_id)
    assert response.status_code == 200


def test_delete_storage_location_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.delete_storage_location", new_callable=AsyncMock, side_effect=EntityNotFound("gone")):
        assert client.delete(f"/storage_location/{uuid4()}").status_code == 404
