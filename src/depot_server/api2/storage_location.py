from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo, \
	StorageLocation as DbStorageLocation
from .models.storage_location import StorageLocation, StorageLocationPending

from depot_server.auth import Permission, get_current_user, require
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.errors import AssetNotFound, InvalidAssetRequest

router = APIRouter()


def storage_location_from_orm(entry: DbStorageLocation) -> StorageLocation:
    """Convert a storage location ORM object to API model."""
    return StorageLocation(
        id=entry.pk,
        name=entry.name,
        description=entry.description,
        map_item=getattr(entry, "map_asset_id", None),
        is_subject_to_issuance=getattr(entry, "is_ausgabepflichtig", False),
    )


@router.get("/storage_location", dependencies=[Depends(get_current_user)])
async def get_storage_locations() -> list[StorageLocation]:
    db_locations = await StorageLocationRepo.Db_type.all()
    return [storage_location_from_orm(loc) for loc in db_locations]


@router.get("/storage_location/{location_id}", dependencies=[Depends(get_current_user)])
async def get_storage_location(location_id: UUID) -> StorageLocation:
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if not db_loc:
        raise HTTPException(status_code=404, detail="Storage location not found")
    return storage_location_from_orm(db_loc)


@router.post("/storage_location", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def create_storage_location(loc: StorageLocationPending) -> StorageLocation:
    try:
        if loc.map_item is not None:
            await lifecycle.require_map_asset(loc.map_item)  # validate before a row exists
        db_loc = await StorageLocationRepo.create(name=loc.name, description=loc.description,
                                                  is_ausgabepflichtig=loc.is_subject_to_issuance)
    except InvalidAssetRequest as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if loc.map_item is not None:
        try:
            await lifecycle.set_location_map(db_loc, loc.map_item)
        except InvalidAssetRequest as e:  # map asset changed meanwhile
            await StorageLocationRepo.delete_by_id(db_loc.pk)
            raise HTTPException(status_code=400, detail=str(e)) from e
    return storage_location_from_orm(db_loc)


@router.put("/storage_location/{location_id}", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def update_storage_location(location_id: UUID, payload: StorageLocationPending) -> StorageLocation:
    # fetch
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if not db_loc:
        raise HTTPException(status_code=404, detail="Storage location not found")

    # apply updates
    if payload.name is not None:
        db_loc.name = payload.name
    db_loc.description = payload.description
    db_loc.is_ausgabepflichtig = payload.is_subject_to_issuance

    # saves the location; validates the map asset and releases the previous one (map_item may be None)
    try:
        await lifecycle.set_location_map(db_loc, payload.map_item)
    except InvalidAssetRequest as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except AssetNotFound as e:  # location deleted meanwhile
        raise HTTPException(status_code=404, detail="Storage location not found") from e
    return storage_location_from_orm(db_loc)


@router.delete("/storage_location/{location_id}", dependencies=[Depends(require(Permission.STORAGE_LOCATION_EDIT))])
async def delete_storage_location(location_id: UUID) -> None:
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if db_loc is not None:
        await lifecycle.set_location_map(db_loc, None)  # release the map before the row goes
    await StorageLocationRepo.delete_by_id(location_id)
