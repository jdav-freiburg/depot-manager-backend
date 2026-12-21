from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException

from depot_server.db2.models.item.tag import Tag as DbTag
from depot_server.db2.repository.item.repo_tag import TagRepo
from .models.tag import Tag, TagPending

from depot_server.auth import Permission, get_current_user, require

router = APIRouter()


@router.get("/tag", dependencies=[Depends(get_current_user)])
async def get_tags() -> list[Tag]:
    db_tags = await TagRepo.get_all_tags()
    return [Tag.model_validate(tag, from_attributes=True) for tag in db_tags]


@router.get("/tag/{tag_id}", dependencies=[Depends(get_current_user)])
async def get_tag(tag_id: UUID) -> Tag:
    db_tag = await TagRepo.get_tag_by_id(tag_id)
    if not db_tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    return Tag.model_validate(db_tag, from_attributes=True)


@router.post("/tag", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def create_tag(tag: TagPending) -> Tag:
    db_tag = await TagRepo.create_tag(**tag.model_dump(), tag_id=uuid4())
    return Tag.model_validate(db_tag, from_attributes=True)


@router.put("/tag/{tag_id}", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def update_tag(tag_id: UUID, tag: TagPending) -> Tag:
    db_tag: DbTag = await TagRepo.update_tag(tag_id, **tag.model_dump())
    return Tag.model_validate(db_tag, from_attributes=True)


@router.delete("/tag/{tag_id}", dependencies=[Depends(require(Permission.TAG_EDIT))])
async def delete_tag(tag_id: UUID) -> None:
    await TagRepo.delete_tag(tag_id)
