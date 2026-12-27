from uuid import UUID

from depot_server.api2.models.item_group import ItemGroup, ItemGroupPending, PsaCategory
from depot_server.db2.models.item.item_group import ItemGroup as DbItemGroup
from depot_server.db2.models.item.item_group import PsaCategory as DbPsaCategory
from depot_server.db2.repository.base import ItemNotFound
from depot_server.db2.repository.item.repo_item_group import ItemGroupRepo
from depot_server.logic.errors import EntityNotFound, InvalidReference


def item_group_from_orm(item_group: DbItemGroup) -> ItemGroup:
    return ItemGroup(
        id=item_group.id,
        name=item_group.name,
        description=item_group.description,
        manufacturer=item_group.manufacturer,
        model=item_group.model,
        enforce_exact_item=item_group.enforce_exact_item,
        id_prefix=item_group.id_prefix,
        max_lifespan=item_group.max_lifespan,
        max_usage_span=item_group.max_usage_span,
        psa_category=PsaCategory(item_group.psa_category),
        data=item_group.data,
        parent=item_group.parent_id,
    )


def _db_values(item_group: ItemGroupPending) -> dict[str, object]:
    values = item_group.model_dump()
    values["psa_category"] = DbPsaCategory(item_group.psa_category)
    return values


async def get_item_groups() -> list[ItemGroup]:
    return [item_group_from_orm(item_group) for item_group in await ItemGroupRepo.get_all()]


async def get_item_group(item_group_id: UUID) -> ItemGroup:
    db_item_group = await ItemGroupRepo.get_by_id(item_group_id)
    if not db_item_group:
        raise EntityNotFound("ItemGroup not found")
    return item_group_from_orm(db_item_group)


async def create_item_group(item_group: ItemGroupPending) -> ItemGroup:
    try:
        return item_group_from_orm(await ItemGroupRepo.create(**_db_values(item_group)))
    except ItemNotFound as ex:
        raise InvalidReference(str(ex)) from ex


async def update_item_group(item_group_id: UUID, item_group: ItemGroupPending) -> ItemGroup:
    parent_id = item_group.parent
    if parent_id is not None and await ItemGroupRepo.get_by_id(parent_id) is None:
        raise InvalidReference(f"Parent ItemGroup {parent_id} not found")
    values = _db_values(item_group)
    # `parent` is the FK relation on the ORM model and expects an ItemGroup; the API sends the raw key
    del values["parent"]
    values["parent_id"] = parent_id
    try:
        return item_group_from_orm(await ItemGroupRepo.update_item_group(item_group_id, **values))
    except ItemNotFound as ex:
        raise EntityNotFound("ItemGroup not found") from ex


async def delete_item_group(item_group_id: UUID) -> None:
    try:
        await ItemGroupRepo.delete_by_id(item_group_id)
    except ItemNotFound as ex:
        raise EntityNotFound("ItemGroup not found") from ex
