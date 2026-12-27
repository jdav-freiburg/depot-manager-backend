"""logic/storage_location.py against the test database and the real asset lifecycle."""
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest

from depot_server.api2.models.storage_location import StorageLocation, StorageLocationPending
from depot_server.auth import CurrentUser
from depot_server.db2.models import StorageLocation as DbStorageLocation
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic import storage_location as location_logic
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.errors import AssetNotFound, InvalidAssetRequest
from depot_server.logic.assets.service import AssetService
from depot_server.logic.errors import EntityNotFound

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nmap\n%%EOF"
PDF2 = b"%PDF-1.4\nmap2\n%%EOF"


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _asset(service: AssetService, user: CurrentUser, data: bytes = PDF,
                 visibility: Visibility = Visibility.MEMBER) -> UUID:
    return (await service.upload(user, _chunks(data), "m.pdf", "map", visibility, None, None)).asset.id


def _pending(map_item: UUID | None = None, **overrides: object) -> StorageLocationPending:
    values: dict[str, object] = {"name": "Loc", "description": "d", "map_item": map_item,
                                 "is_subject_to_issuance": False}
    values.update(overrides)
    return StorageLocationPending(**values)  # type: ignore[arg-type]  # keyword dict built from overrides


async def _is_binned(asset_id: UUID) -> bool:
    asset = await AssetRepo.get_any(asset_id)
    assert asset is not None
    return asset.deleted_at is not None


# ---- read ----

async def test_storage_location_from_orm_maps_fields(tortoise_db: None) -> None:
    row = await DbStorageLocation.create(id=uuid4(), name="Keller", description="unten", is_ausgabepflichtig=True)

    loc = location_logic.storage_location_from_orm(row)

    assert loc == StorageLocation(id=row.id, name="Keller", description="unten", map_item=None,
                                  is_subject_to_issuance=True)


async def test_get_storage_locations_empty_and_listing(tortoise_db: None) -> None:
    assert await location_logic.get_storage_locations() == []
    a = await location_logic.create_storage_location(_pending(name="a"))
    b = await location_logic.create_storage_location(_pending(name="b"))

    assert {loc.id for loc in await location_logic.get_storage_locations()} == {a.id, b.id}


async def test_get_storage_location_unknown_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound, match="Storage location not found"):
        await location_logic.get_storage_location(uuid4())


# ---- create ----

async def test_create_stores_is_subject_to_issuance(tortoise_db: None) -> None:
    created = await location_logic.create_storage_location(_pending(is_subject_to_issuance=True))

    assert created.is_subject_to_issuance is True and created.map_item is None
    stored = await location_logic.get_storage_location(created.id)
    assert stored == created
    assert (await DbStorageLocation.get(id=created.id)).is_ausgabepflichtig is True


async def test_create_with_map_counts_as_reference(service: AssetService, manager: CurrentUser) -> None:
    asset_id = await _asset(service, manager)

    created = await location_logic.create_storage_location(_pending(asset_id))

    assert created.map_item == asset_id
    asset = await AssetRepo.get_live(asset_id)
    assert asset is not None
    assert await lifecycle.reference_count(asset) == 1
    assert asset.released_at is None  # claimed: the sweep must not bin it
    assert (await location_logic.get_storage_location(created.id)).map_item == asset_id


async def test_create_with_internal_or_unknown_map_is_rejected_without_row(
        service: AssetService, manager: CurrentUser) -> None:
    internal = await _asset(service, manager, visibility=Visibility.INTERNAL)

    for map_item in (internal, uuid4()):
        with patch("depot_server.logic.storage_location.StorageLocationRepo.create", new_callable=AsyncMock,
                   wraps=location_logic.StorageLocationRepo.create) as create:
            with pytest.raises(InvalidAssetRequest):
                await location_logic.create_storage_location(_pending(map_item))
            create.assert_not_called()  # validated before a row exists

    assert await DbStorageLocation.all().count() == 0


async def test_create_removes_row_when_map_becomes_invalid_meanwhile(
        service: AssetService, manager: CurrentUser) -> None:
    """Compensating delete: the map asset was valid at the first check but fails when it is attached."""
    asset_id = await _asset(service, manager)

    with patch("depot_server.logic.storage_location.lifecycle.set_location_map", new_callable=AsyncMock,
               side_effect=InvalidAssetRequest("map asset changed")) as set_map:
        with pytest.raises(InvalidAssetRequest, match="map asset changed"):
            await location_logic.create_storage_location(_pending(asset_id))

    set_map.assert_awaited_once()
    assert await DbStorageLocation.all().count() == 0
    asset = await AssetRepo.get_live(asset_id)
    assert asset is not None and await lifecycle.reference_count(asset) == 0


# ---- update ----

async def test_update_changes_plain_fields(tortoise_db: None) -> None:
    created = await location_logic.create_storage_location(_pending(name="old", description="old"))

    updated = await location_logic.update_storage_location(
        created.id, _pending(name="Updated", description="Updated Desc", is_subject_to_issuance=True))

    assert updated == StorageLocation(id=created.id, name="Updated", description="Updated Desc", map_item=None,
                                      is_subject_to_issuance=True)
    row = await DbStorageLocation.get(id=created.id)
    assert (row.name, row.description, row.is_ausgabepflichtig) == ("Updated", "Updated Desc", True)


async def test_update_without_name_keeps_name(tortoise_db: None) -> None:
    created = await location_logic.create_storage_location(_pending(name="keep"))

    payload = StorageLocationPending.model_construct(name=None, description="new", map_item=None,
                                                     is_subject_to_issuance=False)
    updated = await location_logic.update_storage_location(created.id, payload)

    assert updated.name == "keep" and updated.description == "new"


async def test_update_unknown_location_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound, match="Storage location not found"):
        await location_logic.update_storage_location(uuid4(), _pending())


async def test_update_location_deleted_meanwhile_raises_entity_not_found(tortoise_db: None) -> None:
    created = await location_logic.create_storage_location(_pending())

    with patch("depot_server.logic.storage_location.lifecycle.set_location_map", new_callable=AsyncMock,
               side_effect=AssetNotFound("storage location gone")):
        with pytest.raises(EntityNotFound, match="Storage location not found"):
            await location_logic.update_storage_location(created.id, _pending())


async def test_update_rejects_internal_and_unknown_map_and_keeps_current(
        service: AssetService, manager: CurrentUser) -> None:
    current = await _asset(service, manager)
    internal = await _asset(service, manager, PDF2, Visibility.INTERNAL)
    created = await location_logic.create_storage_location(_pending(current))

    for map_item in (internal, uuid4()):
        with pytest.raises(InvalidAssetRequest):
            await location_logic.update_storage_location(created.id, _pending(map_item))

    assert (await location_logic.get_storage_location(created.id)).map_item == current
    assert not await _is_binned(current)


async def test_update_to_new_map_releases_old_map(service: AssetService, manager: CurrentUser) -> None:
    old, new = await _asset(service, manager), await _asset(service, manager, PDF2)
    created = await location_logic.create_storage_location(_pending(old))

    updated = await location_logic.update_storage_location(created.id, _pending(new))

    assert updated.map_item == new
    assert await _is_binned(old)  # unreferenced -> binned at once
    with pytest.raises(AssetNotFound):
        await service.get_readable(manager, old)
    new_asset = await AssetRepo.get_live(new)
    assert new_asset is not None and await lifecycle.reference_count(new_asset) == 1


async def test_update_with_same_map_keeps_it(service: AssetService, manager: CurrentUser) -> None:
    asset_id = await _asset(service, manager)
    created = await location_logic.create_storage_location(_pending(asset_id))

    updated = await location_logic.update_storage_location(created.id, _pending(asset_id, name="renamed"))

    assert updated.map_item == asset_id and updated.name == "renamed"
    assert not await _is_binned(asset_id)


async def test_update_without_map_removes_and_releases_map(service: AssetService, manager: CurrentUser) -> None:
    asset_id = await _asset(service, manager)
    created = await location_logic.create_storage_location(_pending(asset_id))

    updated = await location_logic.update_storage_location(created.id, _pending(None))

    assert updated.map_item is None
    assert (await DbStorageLocation.get(id=created.id)).map_asset_id is None  # type: ignore[attr-defined]
    assert await _is_binned(asset_id)


async def test_update_keeps_old_map_that_other_location_still_uses(
        service: AssetService, manager: CurrentUser) -> None:
    shared, other = await _asset(service, manager), await _asset(service, manager, PDF2)
    first = await location_logic.create_storage_location(_pending(shared))
    await location_logic.create_storage_location(_pending(shared, name="second"))

    await location_logic.update_storage_location(first.id, _pending(other))

    assert not await _is_binned(shared)


# ---- delete ----

async def test_delete_releases_map(service: AssetService, manager: CurrentUser) -> None:
    asset_id = await _asset(service, manager)
    created = await location_logic.create_storage_location(_pending(asset_id))

    await location_logic.delete_storage_location(created.id)

    assert await DbStorageLocation.all().count() == 0
    assert await _is_binned(asset_id)
    with pytest.raises(AssetNotFound):
        await service.get_readable(manager, asset_id)


async def test_delete_without_map(tortoise_db: None) -> None:
    created = await location_logic.create_storage_location(_pending())

    await location_logic.delete_storage_location(created.id)

    with pytest.raises(EntityNotFound):
        await location_logic.get_storage_location(created.id)


@pytest.mark.xfail(strict=True, reason="BUG: delete_storage_location leaks the repository's ItemNotFound instead of "
                                       "a logic error, so the API answers 500 instead of 404")
async def test_delete_unknown_location_raises_entity_not_found(tortoise_db: None) -> None:
    with pytest.raises(EntityNotFound):
        await location_logic.delete_storage_location(uuid4())
