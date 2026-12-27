from uuid import UUID

from fastapi import APIRouter, Depends

from depot_server.auth import Permission, get_current_user, require
from depot_server.logic import item_group as item_group_logic

from .errors import LogicErrorRoute
from .models.item_group import ItemGroup, ItemGroupPending

router = APIRouter(route_class=LogicErrorRoute)


@router.get("/item_group", dependencies=[Depends(get_current_user)])
async def get_item_groups() -> list[ItemGroup]:
    """Retrieve all item_groups"""
    return await item_group_logic.get_item_groups()


@router.get("/item_group/{item_group_id}", dependencies=[Depends(get_current_user)])
async def get_item_group(item_group_id: UUID) -> ItemGroup:
    """Retrieve a single item_group by id"""
    return await item_group_logic.get_item_group(item_group_id)


@router.post("/item_group", dependencies=[Depends(require(Permission.ITEM_GROUP_EDIT))])
async def create_item_group(item_group: ItemGroupPending) -> ItemGroup:
    """Create a new item_group"""
    return await item_group_logic.create_item_group(item_group)


@router.put("/item_group/{item_group_id}", dependencies=[Depends(require(Permission.ITEM_GROUP_EDIT))])
async def update_item_group(item_group_id: UUID, item_group: ItemGroupPending) -> ItemGroup:
    """Update an existing item_group"""
    return await item_group_logic.update_item_group(item_group_id, item_group)


@router.delete("/item_group/{item_group_id}", dependencies=[Depends(require(Permission.ITEM_GROUP_EDIT))])
async def delete_item_group(item_group_id: UUID) -> None:
    """Delete an item_group"""
    await item_group_logic.delete_item_group(item_group_id)
