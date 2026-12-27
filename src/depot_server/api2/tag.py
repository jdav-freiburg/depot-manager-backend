from uuid import UUID

from fastapi import APIRouter, Depends

from depot_server.auth import Permission, get_current_user, require
from depot_server.logic import tag as tag_logic

from .errors import LogicErrorRoute
from .models.tag import Tag, TagPending

router = APIRouter(route_class=LogicErrorRoute)


@router.get("/tag", dependencies=[Depends(get_current_user)])
async def get_tags() -> list[Tag]:
    return await tag_logic.get_tags()


@router.get("/tag/{tag_id}", dependencies=[Depends(get_current_user)])
async def get_tag(tag_id: UUID) -> Tag:
    return await tag_logic.get_tag(tag_id)


@router.post("/tag", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def create_tag(tag: TagPending) -> Tag:
    return await tag_logic.create_tag(tag)


@router.put("/tag/{tag_id}", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def update_tag(tag_id: UUID, tag: TagPending) -> Tag:
    return await tag_logic.update_tag(tag_id, tag)


@router.delete("/tag/{tag_id}", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def delete_tag(tag_id: UUID) -> None:
    await tag_logic.delete_tag(tag_id)
