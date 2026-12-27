from uuid import UUID

from depot_server.api2.models.storage_location import StorageLocation, StorageLocationPending
from depot_server.db2.models import StorageLocation as DbStorageLocation
from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.errors import AssetNotFound, InvalidAssetRequest
from depot_server.logic.errors import EntityNotFound

_NOT_FOUND = "Storage location not found"


def storage_location_from_orm(entry: DbStorageLocation) -> StorageLocation:
    """Convert a storage location ORM object to API model."""
    return StorageLocation(
        id=entry.pk,
        name=entry.name,
        description=entry.description,
        map_item=getattr(entry, "map_asset_id", None),
        is_subject_to_issuance=getattr(entry, "is_ausgabepflichtig", False),
    )


async def get_storage_locations() -> list[StorageLocation]:
    return [storage_location_from_orm(loc) for loc in await StorageLocationRepo.Db_type.all()]


async def get_storage_location(location_id: UUID) -> StorageLocation:
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if not db_loc:
        raise EntityNotFound(_NOT_FOUND)
    return storage_location_from_orm(db_loc)


async def create_storage_location(loc: StorageLocationPending) -> StorageLocation:
    """Raises InvalidAssetRequest for an unusable map asset."""
    if loc.map_item is not None:
        await lifecycle.require_map_asset(loc.map_item)  # validate before a row exists
    db_loc = await StorageLocationRepo.create(name=loc.name, description=loc.description,
                                              is_ausgabepflichtig=loc.is_subject_to_issuance)
    if loc.map_item is not None:
        try:
            await lifecycle.set_location_map(db_loc, loc.map_item)
        except InvalidAssetRequest:  # map asset changed meanwhile
            await StorageLocationRepo.delete_by_id(db_loc.pk)
            raise
    return storage_location_from_orm(db_loc)


async def update_storage_location(location_id: UUID, payload: StorageLocationPending) -> StorageLocation:
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if not db_loc:
        raise EntityNotFound(_NOT_FOUND)

    if payload.name is not None:
        db_loc.name = payload.name
    db_loc.description = payload.description
    db_loc.is_ausgabepflichtig = payload.is_subject_to_issuance

    # saves the location; validates the map asset and releases the previous one (map_item may be None)
    try:
        await lifecycle.set_location_map(db_loc, payload.map_item)
    except AssetNotFound as e:  # location deleted meanwhile
        raise EntityNotFound(_NOT_FOUND) from e
    return storage_location_from_orm(db_loc)


async def delete_storage_location(location_id: UUID) -> None:
    db_loc = await StorageLocationRepo.get_by_id(location_id)
    if db_loc is None:
        raise EntityNotFound(_NOT_FOUND)
    await lifecycle.set_location_map(db_loc, None)  # release the map before the row goes
    await StorageLocationRepo.delete_by_id(location_id)
