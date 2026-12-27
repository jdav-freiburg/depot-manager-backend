from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from depot_server.api2.announcement import router
from depot_server.api2.models.announcement import Announcement, AnnouncementPending
from depot_server.logic.errors import EntityNotFound

from .conftest import AsUser, awaited

LOGIC = "depot_server.api2.announcement.announcement_logic"


@pytest.fixture
def client(as_user: AsUser) -> TestClient:
    """Create a FastAPI test client with the announcement router (authenticated as admin, user id u1)"""
    app = FastAPI()
    app.include_router(router)
    as_user(app, "admin")
    return TestClient(app)


def _announcement(announcement_id: UUID | None = None, **overrides: object) -> Announcement:
    now = datetime(2030, 1, 1, 12, 0, 0)
    values: dict[str, object] = {
        "id": announcement_id or uuid4(), "author": "author", "timestamp": now, "title": "Test Announcement",
        "text": "This is a test announcement", "expires": now + timedelta(days=7), "is_visible": True,
        "is_pinned": False,
    }
    values.update(overrides)
    return Announcement(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {"title": "New Announcement", "text": "New test text",
                                  "expires": "2030-01-08T12:00:00", "is_visible": True, "is_pinned": False}
    payload.update(overrides)
    return payload


def test_get_announcements_returns_logic_result(client: TestClient) -> None:
    announcement = _announcement()
    with patch(f"{LOGIC}.get_announcements", new_callable=AsyncMock, return_value=[announcement]) as get_all:
        response = client.get("/announcement")

    get_all.assert_awaited_once_with()
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == str(announcement.id)
    assert data[0]["author"] == "author"
    assert data[0]["is_visible"] is True


def test_get_announcement_passes_id_to_logic(client: TestClient) -> None:
    announcement = _announcement(title="Single Announcement")
    with patch(f"{LOGIC}.get_announcement", new_callable=AsyncMock, return_value=announcement) as get_one:
        response = client.get(f"/announcement/{announcement.id}")

    get_one.assert_awaited_once_with(announcement.id)
    assert response.status_code == 200
    assert response.json()["title"] == "Single Announcement"


def test_get_announcement_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.get_announcement", new_callable=AsyncMock,
               side_effect=EntityNotFound("Announcement not found")):
        response = client.get(f"/announcement/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Announcement not found"}


def test_create_announcement_passes_user_id_as_author_and_payload(client: TestClient) -> None:
    created = _announcement(author="u1", title="New Announcement")
    with patch(f"{LOGIC}.create_announcement", new_callable=AsyncMock, return_value=created) as create:
        # an author in the body is not part of AnnouncementPending and must be ignored
        response = client.post("/announcement", json=_payload(author="somebody else"))

    create.assert_awaited_once_with("u1", AnnouncementPending(**_payload()))  # type: ignore[arg-type]
    assert response.status_code == 200
    assert response.json()["author"] == "u1"


def test_create_announcement_allows_null_expiry(client: TestClient) -> None:
    with patch(f"{LOGIC}.create_announcement", new_callable=AsyncMock,
               return_value=_announcement(expires=None)) as create:
        assert client.post("/announcement", json=_payload(expires=None)).status_code == 200

    assert awaited(create).args[1].expires is None


@pytest.mark.parametrize("payload", [{}, {"title": "t"}, {"title": "t", "text": "x"},
                                     _payload(expires="not a date")])
def test_create_announcement_with_invalid_body_is_422(client: TestClient, payload: dict[str, object]) -> None:
    with patch(f"{LOGIC}.create_announcement", new_callable=AsyncMock) as create:
        assert client.post("/announcement", json=payload).status_code == 422
    create.assert_not_called()


def test_update_announcement_passes_id_and_payload(client: TestClient) -> None:
    announcement_id = uuid4()
    updated = _announcement(announcement_id, title="Updated Announcement", is_pinned=True)
    payload = _payload(title="Updated Announcement", text="Updated text", is_pinned=True)
    with patch(f"{LOGIC}.update_announcement", new_callable=AsyncMock, return_value=updated) as update:
        response = client.put(f"/announcement/{announcement_id}", json=payload)

    update.assert_awaited_once_with(announcement_id, AnnouncementPending(**payload))  # type: ignore[arg-type]
    assert response.status_code == 200
    assert response.json()["is_pinned"] is True


def test_update_announcement_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.update_announcement", new_callable=AsyncMock, side_effect=EntityNotFound("gone")):
        response = client.put(f"/announcement/{uuid4()}", json=_payload())

    assert response.status_code == 404


def test_delete_announcement_passes_id_to_logic(client: TestClient) -> None:
    announcement_id = uuid4()
    with patch(f"{LOGIC}.delete_announcement", new_callable=AsyncMock, return_value=None) as delete:
        response = client.delete(f"/announcement/{announcement_id}")

    delete.assert_awaited_once_with(announcement_id)
    assert response.status_code == 200


def test_delete_announcement_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.delete_announcement", new_callable=AsyncMock, side_effect=EntityNotFound("gone")):
        assert client.delete(f"/announcement/{uuid4()}").status_code == 404
