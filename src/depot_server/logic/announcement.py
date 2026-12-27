from uuid import UUID

from depot_server.api2.models.announcement import Announcement, AnnouncementPending
from depot_server.db2.models.news import NewsEntry
from depot_server.db2.repository.base import ItemNotFound
from depot_server.db2.repository.repo_news import NewsRepo
from depot_server.logic.errors import EntityNotFound


def announcement_from_orm(entry: NewsEntry) -> Announcement:
    a = Announcement(
        id=entry.pk,
        author=entry.author,
        timestamp=entry.timestamp,
        title=entry.title,
        text=entry.text,
        expires=entry.expires,
        is_visible=entry.is_visible,
        is_pinned=entry.is_pinned
    )
    return a


async def get_announcements() -> list[Announcement]:
    return [announcement_from_orm(entry) for entry in await NewsRepo.get_all_announcements()]


async def get_announcement(announcement_id: UUID) -> Announcement:
    entry = await NewsRepo.get_announcement_by_id(announcement_id)
    if not entry:
        raise EntityNotFound("Announcement not found")
    return announcement_from_orm(entry)


async def create_announcement(author: str, announcement: AnnouncementPending) -> Announcement:
    entry = await NewsRepo.create_announcement(author=author, **announcement.model_dump())
    return announcement_from_orm(entry)


async def update_announcement(announcement_id: UUID, announcement: AnnouncementPending) -> Announcement:
    try:
        entry = await NewsRepo.update_announcement(announcement_id, **announcement.model_dump())
    except ItemNotFound as ex:
        raise EntityNotFound("Announcement not found") from ex
    return announcement_from_orm(entry)


async def delete_announcement(announcement_id: UUID) -> None:
    try:
        await NewsRepo.delete_announcement(announcement_id)
    except ItemNotFound as ex:
        raise EntityNotFound("Announcement not found") from ex
