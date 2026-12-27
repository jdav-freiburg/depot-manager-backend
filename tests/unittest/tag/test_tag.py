from uuid import uuid4

import pytest

from depot_server.api2.models.tag import Tag, TagPending
from depot_server.db2.models import Tag as DbTag
from depot_server.logic import tag as tag_logic
from depot_server.logic.errors import EntityNotFound

pytestmark = pytest.mark.asyncio


async def test_get_tags_empty(tortoise_db: None) -> None:
    assert await tag_logic.get_tags() == []


async def test_create_tag_persists_and_returns_api_model(tortoise_db: None) -> None:
    created = await tag_logic.create_tag(TagPending(name="new_tag", description="new desc", color="#123456"))

    assert isinstance(created, Tag)
    assert (created.name, created.description, created.color) == ("new_tag", "new desc", "#123456")
    row = await DbTag.get(id=created.id)
    assert (row.name, row.description, row.color) == ("new_tag", "new desc", "#123456")


async def test_create_tag_generates_distinct_ids(tortoise_db: None) -> None:
    pending = TagPending(name="t", description="d", color="#000000")
    first, second = await tag_logic.create_tag(pending), await tag_logic.create_tag(pending)

    assert first.id != second.id
    assert {t.id for t in await tag_logic.get_tags()} == {first.id, second.id}


async def test_get_tag_returns_row(tortoise_db: None) -> None:
    created = await tag_logic.create_tag(TagPending(name="single_tag", description="desc", color="#ff0000"))

    assert await tag_logic.get_tag(created.id) == created


async def test_get_tag_normalizes_stored_color(tortoise_db: None) -> None:
    """The ORM -> API conversion lower-cases a colour that was stored in upper case."""
    row = await DbTag.create(id=uuid4(), name="color_test", description="d", color="#FF00FF")

    assert (await tag_logic.get_tag(row.id)).color == "#ff00ff"
    assert [t.color for t in await tag_logic.get_tags()] == ["#ff00ff"]


async def test_get_tag_unknown_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound, match="Tag not found"):
        await tag_logic.get_tag(uuid4())


async def test_update_tag_changes_row_and_keeps_id(tortoise_db: None) -> None:
    created = await tag_logic.create_tag(TagPending(name="old", description="old", color="#000000"))

    updated = await tag_logic.update_tag(
        created.id, TagPending(name="updated_tag", description="updated desc", color="#AABBCC"))

    assert updated.id == created.id
    assert (updated.name, updated.description) == ("updated_tag", "updated desc")
    assert updated.color == "#aabbcc"  # response model normalises ...
    assert (await DbTag.get(id=created.id)).color == "#AABBCC"  # ... TagPending does not, the row keeps it as sent
    assert len(await tag_logic.get_tags()) == 1


async def test_delete_tag_removes_row(tortoise_db: None) -> None:
    created = await tag_logic.create_tag(TagPending(name="t", description="d", color="#000000"))

    await tag_logic.delete_tag(created.id)

    assert await DbTag.filter(id=created.id).count() == 0
    with pytest.raises(EntityNotFound):
        await tag_logic.get_tag(created.id)


@pytest.mark.xfail(strict=True, reason="BUG: update_tag leaks the repository's ItemNotFound instead of a logic "
                                       "error, so the API answers 500 instead of 404")
async def test_update_unknown_tag_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await tag_logic.update_tag(uuid4(), TagPending(name="t", description="d", color="#000000"))


@pytest.mark.xfail(strict=True, reason="BUG: delete_tag leaks the repository's ItemNotFound instead of a logic "
                                       "error, so the API answers 500 instead of 404")
async def test_delete_unknown_tag_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await tag_logic.delete_tag(uuid4())
