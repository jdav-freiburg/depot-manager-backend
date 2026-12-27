from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from depot_server.api2.models.announcement import Announcement, AnnouncementPending
from depot_server.db2.models.news import NewsEntry
from depot_server.logic import announcement as announcement_logic
from depot_server.logic.errors import EntityNotFound

pytestmark = pytest.mark.asyncio


def _pending(**overrides: object) -> AnnouncementPending:
    values: dict[str, object] = {"title": "New Announcement", "text": "New test text",
                                 "expires": datetime(2030, 1, 8, 12, 0, 0, tzinfo=timezone.utc)}
    values.update(overrides)
    return AnnouncementPending(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


async def test_get_announcements_empty(tortoise_db: None) -> None:
    assert await announcement_logic.get_announcements() == []


async def test_create_announcement_sets_author_and_timestamp(tortoise_db: None) -> None:
    before = datetime.now(timezone.utc)

    created = await announcement_logic.create_announcement("u1", _pending(is_visible=True, is_pinned=True))

    assert isinstance(created, Announcement)
    assert created.author == "u1"
    assert (created.title, created.text) == ("New Announcement", "New test text")
    assert created.is_visible is True and created.is_pinned is True
    assert created.timestamp >= before - timedelta(seconds=1)  # set by the database model, not by the caller
    row = await NewsEntry.get(id=created.id)
    assert (row.author, row.title, row.text) == ("u1", "New Announcement", "New test text")


async def test_create_announcement_defaults_to_hidden_and_unpinned(tortoise_db: None) -> None:
    created = await announcement_logic.create_announcement("u1", _pending())

    assert created.is_visible is False and created.is_pinned is False


async def test_get_announcement_returns_row_as_api_model(tortoise_db: None) -> None:
    created = await announcement_logic.create_announcement("u1", _pending(title="Single Announcement"))

    fetched = await announcement_logic.get_announcement(created.id)

    assert fetched == created
    assert fetched.title == "Single Announcement"


async def test_get_announcements_lists_all(tortoise_db: None) -> None:
    a = await announcement_logic.create_announcement("u1", _pending(title="a"))
    b = await announcement_logic.create_announcement("u2", _pending(title="b"))

    assert {x.id: x.author for x in await announcement_logic.get_announcements()} == {a.id: "u1", b.id: "u2"}


async def test_get_announcement_unknown_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound, match="Announcement not found"):
        await announcement_logic.get_announcement(uuid4())


async def test_update_announcement_changes_fields_but_keeps_author(tortoise_db: None) -> None:
    created = await announcement_logic.create_announcement("u1", _pending())

    updated = await announcement_logic.update_announcement(
        created.id, _pending(title="Updated Announcement", text="Updated text", is_pinned=True, is_visible=True))

    assert updated.id == created.id and updated.author == "u1"
    assert (updated.title, updated.text) == ("Updated Announcement", "Updated text")
    assert updated.is_pinned is True and updated.is_visible is True
    assert (await NewsEntry.get(id=created.id)).title == "Updated Announcement"
    assert len(await announcement_logic.get_announcements()) == 1


async def test_delete_announcement_removes_row(tortoise_db: None) -> None:
    created = await announcement_logic.create_announcement("u1", _pending())

    await announcement_logic.delete_announcement(created.id)

    assert await NewsEntry.all().count() == 0
    with pytest.raises(EntityNotFound):
        await announcement_logic.get_announcement(created.id)


@pytest.mark.xfail(strict=True, reason="BUG: update_announcement leaks the repository's ItemNotFound instead of a "
                                       "logic error, so the API answers 500 instead of 404")
async def test_update_unknown_announcement_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await announcement_logic.update_announcement(uuid4(), _pending())


@pytest.mark.xfail(strict=True, reason="BUG: delete_announcement leaks the repository's ItemNotFound instead of a "
                                       "logic error, so the API answers 500 instead of 404")
async def test_delete_unknown_announcement_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await announcement_logic.delete_announcement(uuid4())
