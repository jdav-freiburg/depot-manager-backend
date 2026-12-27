from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from depot_server.api2.models.tag import Tag, TagPending
from depot_server.api2.tag import router
from depot_server.logic.errors import EntityNotFound

from .conftest import AsUser

LOGIC = "depot_server.api2.tag.tag_logic"


# Pydantic model tests
@pytest.mark.parametrize(
    "input_color,expected",
    [
        ("#FF00FF", "#ff00ff"),
        ("  #AbCdEf  ", "#abcdef"),
        ("#000000", "#000000"),
    ],
)
def test_color_normalizes_to_lowercase_and_strips(input_color: str, expected: str) -> None:
    t = Tag(id=uuid4(), name="tag", description="d", color=input_color)
    assert t.color == expected


@pytest.mark.parametrize(
    "bad_color",
    [
        "#GGGGGG",  # invalid hex digits
        "123456",  # missing '#'
        "#FFF",  # wrong length
        "#FFFFF",  # wrong length
        "#12345G",  # invalid char
        "",  # empty
        None,  # null
    ],
)
def test_invalid_colors_raise_validation_error(bad_color: str | None) -> None:
    with pytest.raises(ValidationError):
        Tag(id=uuid4(), name="tag", description="d", color=bad_color)


# API endpoint tests with mocked logic layer
@pytest.fixture
def client(as_user: AsUser) -> TestClient:
    """Create a FastAPI test client with the tag router"""
    app = FastAPI()
    app.include_router(router)
    as_user(app, "admin")
    return TestClient(app)


def _tag(**overrides: str) -> Tag:
    values = {"id": uuid4(), "name": "tag", "description": "desc", "color": "#abcdef", **overrides}
    return Tag(**values)


def test_get_tags_returns_logic_result(client: TestClient) -> None:
    tag = _tag(name="test_tag")
    with patch(f"{LOGIC}.get_tags", new_callable=AsyncMock, return_value=[tag]) as get_tags:
        response = client.get("/tag")

    get_tags.assert_awaited_once_with()
    assert response.status_code == 200
    assert response.json() == [{"id": str(tag.id), "name": "test_tag", "description": "desc", "color": "#abcdef"}]


def test_get_tag_passes_id_to_logic(client: TestClient) -> None:
    tag = _tag(name="single_tag")
    with patch(f"{LOGIC}.get_tag", new_callable=AsyncMock, return_value=tag) as get_tag:
        response = client.get(f"/tag/{tag.id}")

    get_tag.assert_awaited_once_with(tag.id)
    assert response.status_code == 200
    assert response.json()["id"] == str(tag.id)
    assert response.json()["name"] == "single_tag"


def test_get_tag_with_invalid_uuid_is_422(client: TestClient) -> None:
    with patch(f"{LOGIC}.get_tag", new_callable=AsyncMock) as get_tag:
        assert client.get("/tag/not-a-uuid").status_code == 422
    get_tag.assert_not_called()


def test_get_tag_not_found_maps_to_404(client: TestClient) -> None:
    with patch(f"{LOGIC}.get_tag", new_callable=AsyncMock, side_effect=EntityNotFound("Tag not found")):
        response = client.get(f"/tag/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Tag not found"}


def test_create_tag_passes_payload_to_logic(client: TestClient) -> None:
    created = _tag(name="new_tag", description="new desc", color="#123456")
    with patch(f"{LOGIC}.create_tag", new_callable=AsyncMock, return_value=created) as create_tag:
        response = client.post("/tag", json={"name": "new_tag", "description": "new desc", "color": "#123456"})

    create_tag.assert_awaited_once_with(TagPending(name="new_tag", description="new desc", color="#123456"))
    assert response.status_code == 200
    assert response.json()["name"] == "new_tag"


@pytest.mark.parametrize("payload", [{}, {"name": "n", "description": "d"}, {"name": "n", "color": "#000000"}])
def test_create_tag_with_incomplete_body_is_422(client: TestClient, payload: dict[str, str]) -> None:
    with patch(f"{LOGIC}.create_tag", new_callable=AsyncMock) as create_tag:
        assert client.post("/tag", json=payload).status_code == 422
    create_tag.assert_not_called()


def test_update_tag_passes_id_and_payload_unchanged(client: TestClient) -> None:
    updated = _tag(name="updated_tag", description="updated desc", color="#aabbcc")
    with patch(f"{LOGIC}.update_tag", new_callable=AsyncMock, return_value=updated) as update_tag:
        response = client.put(
            f"/tag/{updated.id}", json={"name": "updated_tag", "description": "updated desc", "color": "#AABBCC"})

    # TagPending does not normalise the colour; the response model does
    update_tag.assert_awaited_once_with(
        updated.id, TagPending(name="updated_tag", description="updated desc", color="#AABBCC"))
    assert response.status_code == 200
    assert response.json()["name"] == "updated_tag"


def test_delete_tag_passes_id_to_logic(client: TestClient) -> None:
    tag_id = uuid4()
    with patch(f"{LOGIC}.delete_tag", new_callable=AsyncMock, return_value=None) as delete_tag:
        response = client.delete(f"/tag/{tag_id}")

    delete_tag.assert_awaited_once_with(tag_id)
    assert response.status_code == 200


@pytest.mark.parametrize("method,path", [("put", "/tag/{id}"), ("delete", "/tag/{id}")])
def test_unknown_tag_error_maps_to_404(client: TestClient, method: str, path: str) -> None:
    name = "update_tag" if method == "put" else "delete_tag"
    with patch(f"{LOGIC}.{name}", new_callable=AsyncMock, side_effect=EntityNotFound("Tag not found")):
        kwargs = {"json": {"name": "n", "description": "d", "color": "#000000"}} if method == "put" else {}
        response = getattr(client, method)(path.format(id=uuid4()), **kwargs)

    assert response.status_code == 404
