from uuid import UUID, uuid4

from depot_server.api2.models.tag import Tag, TagPending
from depot_server.db2.models.item.tag import Tag as DbTag
from depot_server.db2.repository.base import ItemNotFound
from depot_server.db2.repository.item.repo_tag import TagRepo
from depot_server.logic.errors import EntityNotFound


def tag_from_orm(tag: DbTag) -> Tag:
    return Tag.model_validate(tag, from_attributes=True)


async def get_tags() -> list[Tag]:
    return [tag_from_orm(tag) for tag in await TagRepo.get_all_tags()]


async def get_tag(tag_id: UUID) -> Tag:
    db_tag = await TagRepo.get_tag_by_id(tag_id)
    if not db_tag:
        raise EntityNotFound("Tag not found")
    return tag_from_orm(db_tag)


async def create_tag(tag: TagPending) -> Tag:
    return tag_from_orm(await TagRepo.create_tag(**tag.model_dump(), tag_id=uuid4()))


async def update_tag(tag_id: UUID, tag: TagPending) -> Tag:
    try:
        return tag_from_orm(await TagRepo.update_tag(tag_id, **tag.model_dump()))
    except ItemNotFound as ex:
        raise EntityNotFound("Tag not found") from ex


async def delete_tag(tag_id: UUID) -> None:
    try:
        await TagRepo.delete_tag(tag_id)
    except ItemNotFound as ex:
        raise EntityNotFound("Tag not found") from ex
