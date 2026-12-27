from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from depot_server.api2.item_group import router
from depot_server.api2.models.item_group import ItemGroup, ItemGroupPending, PsaCategory
from depot_server.logic.errors import EntityNotFound, InvalidReference

from .conftest import AsUser, awaited

LOGIC = "depot_server.api2.item_group.item_group_logic"


@pytest.fixture
def client(as_user: AsUser) -> TestClient:
    """Create a FastAPI test client with the item_group router"""
    app = FastAPI()
    app.include_router(router)
    as_user(app, "admin")
    return TestClient(app)


def _group(**overrides: object) -> ItemGroup:
    values: dict[str, object] = {"id": uuid4(), "name": "Group A", "id_prefix": "GA", "description": "First group"}
    values.update(overrides)
    return ItemGroup(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


def test_get_item_groups_returns_logic_result(client: TestClient) -> None:
    group = _group()
    with patch(f"{LOGIC}.get_item_groups", new_callable=AsyncMock, return_value=[group]) as get_all:
        response = client.get("/item_group")

    get_all.assert_awaited_once_with()
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == str(group.id)
    assert data[0]["name"] == "Group A"


def test_get_item_group_passes_id_and_serialises_model(client: TestClient) -> None:
    parent = uuid4()
    group = _group(name="Single Group", id_prefix="SG", parent=parent, psa_category=PsaCategory.CAT_2)
    with patch(f"{LOGIC}.get_item_group", new_callable=AsyncMock, return_value=group) as get_one:
        response = client.get(f"/item_group/{group.id}")

    get_one.assert_awaited_once_with(group.id)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(group.id)
    assert data["name"] == "Single Group"
    assert data["id_prefix"] == "SG"
    assert data["parent"] == str(parent)
    assert data["psa_category"] == "cat_2"
    assert data["group_children"] == "NotRequested"


def test_get_item_group_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.get_item_group", new_callable=AsyncMock,
               side_effect=EntityNotFound("ItemGroup not found")):
        response = client.get(f"/item_group/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "ItemGroup not found"}


def test_create_item_group_passes_payload_to_logic(client: TestClient) -> None:
    created = _group(name="New Group", id_prefix="NG", description="Newly created group")
    payload = {"name": "New Group", "id_prefix": "NG", "description": "Newly created group"}
    with patch(f"{LOGIC}.create_item_group", new_callable=AsyncMock, return_value=created) as create:
        response = client.post("/item_group", json=payload)

    create.assert_awaited_once_with(ItemGroupPending(**payload))
    assert response.status_code == 200
    assert response.json()["id"] == str(created.id)


def test_create_item_group_parses_optional_fields(client: TestClient) -> None:
    parent = uuid4()
    payload = {"name": "n", "description": "d", "parent": str(parent), "psa_category": "cat_1",
               "max_lifespan": 3600, "data": {"k": "v"}}
    with patch(f"{LOGIC}.create_item_group", new_callable=AsyncMock, return_value=_group()) as create:
        assert client.post("/item_group", json=payload).status_code == 200

    sent: ItemGroupPending = awaited(create).args[0]
    assert sent.parent == parent and sent.psa_category == PsaCategory.CAT_1
    assert sent.max_lifespan is not None and sent.max_lifespan.total_seconds() == 3600
    assert sent.data == {"k": "v"}


def test_create_item_group_unknown_parent_maps_to_422(client: TestClient) -> None:
    error = InvalidReference("Parent item with id x not found")
    with patch(f"{LOGIC}.create_item_group", new_callable=AsyncMock, side_effect=error):
        response = client.post("/item_group", json={"name": "n", "description": "d", "parent": str(uuid4())})

    assert response.status_code == 422
    assert response.json() == {"detail": "Parent item with id x not found"}


@pytest.mark.parametrize("payload", [{}, {"name": "n"}, {"name": "n", "description": "d", "psa_category": "bogus"},
                                     {"name": "n", "description": "d", "parent": "not-a-uuid"}])
def test_create_item_group_with_invalid_body_is_422(client: TestClient, payload: dict[str, str]) -> None:
    with patch(f"{LOGIC}.create_item_group", new_callable=AsyncMock) as create:
        assert client.post("/item_group", json=payload).status_code == 422
    create.assert_not_called()


def test_update_item_group_passes_id_and_payload(client: TestClient) -> None:
    ig_id: UUID = uuid4()
    updated = _group(id=ig_id, name="Updated Group", id_prefix="UG", description="Updated description")
    payload = {"name": "Updated Group", "id_prefix": "UG", "description": "Updated description"}
    with patch(f"{LOGIC}.update_item_group", new_callable=AsyncMock, return_value=updated) as update:
        response = client.put(f"/item_group/{ig_id}", json=payload)

    update.assert_awaited_once_with(ig_id, ItemGroupPending(**payload))
    assert response.status_code == 200
    assert response.json()["name"] == "Updated Group"


def test_update_item_group_errors_map_to_http(client: TestClient) -> None:
    payload = {"name": "n", "description": "d"}
    with patch(f"{LOGIC}.update_item_group", new_callable=AsyncMock,
               side_effect=EntityNotFound("ItemGroup not found")):
        assert client.put(f"/item_group/{uuid4()}", json=payload).status_code == 404
    with patch(f"{LOGIC}.update_item_group", new_callable=AsyncMock, side_effect=InvalidReference("no parent")):
        assert client.put(f"/item_group/{uuid4()}", json=payload).status_code == 422


def test_delete_item_group_passes_id_to_logic(client: TestClient) -> None:
    ig_id = uuid4()
    with patch(f"{LOGIC}.delete_item_group", new_callable=AsyncMock, return_value=None) as delete:
        response = client.delete(f"/item_group/{ig_id}")

    delete.assert_awaited_once_with(ig_id)
    assert response.status_code == 200


def test_delete_item_group_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.delete_item_group", new_callable=AsyncMock, side_effect=EntityNotFound("gone")):
        response = client.delete(f"/item_group/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "gone"}
