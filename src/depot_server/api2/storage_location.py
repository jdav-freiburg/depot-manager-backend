from uuid import UUID

from fastapi import APIRouter, Depends

from depot_server.auth import Permission, get_current_user, require
from depot_server.logic import storage_location as storage_location_logic

from .errors import LogicErrorRoute
from .models.storage_location import StorageLocation, StorageLocationPending

router = APIRouter(route_class=LogicErrorRoute)


@router.get("/storage_location", dependencies=[Depends(get_current_user)])
async def get_storage_locations() -> list[StorageLocation]:
    return await storage_location_logic.get_storage_locations()


@router.get("/storage_location/{location_id}", dependencies=[Depends(get_current_user)])
async def get_storage_location(location_id: UUID) -> StorageLocation:
    return await storage_location_logic.get_storage_location(location_id)


@router.post("/storage_location", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def create_storage_location(loc: StorageLocationPending) -> StorageLocation:
    return await storage_location_logic.create_storage_location(loc)


@router.put("/storage_location/{location_id}", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def update_storage_location(location_id: UUID, payload: StorageLocationPending) -> StorageLocation:
    return await storage_location_logic.update_storage_location(location_id, payload)


@router.delete("/storage_location/{location_id}", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def delete_storage_location(location_id: UUID) -> None:
    await storage_location_logic.delete_storage_location(location_id)
