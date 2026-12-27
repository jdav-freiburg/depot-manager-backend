from uuid import UUID

from fastapi import APIRouter, Depends

from depot_server.auth import CurrentUser, Permission, get_current_user, require
from depot_server.logic import announcement as announcement_logic

from .errors import LogicErrorRoute
from .models.announcement import Announcement, AnnouncementPending

router = APIRouter(route_class=LogicErrorRoute)


@router.get("/announcement", dependencies=[Depends(get_current_user)])
async def get_announcements() -> list[Announcement]:
    """Retrieve all announcements"""
    return await announcement_logic.get_announcements()


@router.get("/announcement/{announcement_id}", dependencies=[Depends(get_current_user)])
async def get_announcement(announcement_id: UUID) -> Announcement:
    """Retrieve a single announcement by id"""
    return await announcement_logic.get_announcement(announcement_id)


@router.post("/announcement")
async def create_announcement(
        announcement: AnnouncementPending,
        user: CurrentUser = Depends(require(Permission.ANNOUNCEMENT_EDIT)),
) -> Announcement:
    """Create a new announcement"""
    return await announcement_logic.create_announcement(user.id, announcement)


@router.put("/announcement/{announcement_id}", dependencies=[Depends(require(Permission.ANNOUNCEMENT_EDIT))])
async def update_announcement(announcement_id: UUID, announcement: AnnouncementPending) -> Announcement:
    """Update an existing announcement"""
    return await announcement_logic.update_announcement(announcement_id, announcement)


@router.delete("/announcement/{announcement_id}", dependencies=[Depends(require(Permission.ANNOUNCEMENT_EDIT))])
async def delete_announcement(announcement_id: UUID) -> None:
    """Delete an announcement"""
    await announcement_logic.delete_announcement(announcement_id)
