"""API-facing asset use cases: wrap AssetService / lifecycle and return API models or DTOs, never ORM objects."""
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from depot_server.api2.models.asset import AssetInfo, AssetList, AssetPatch, ExternalAssetCreate, Visibility
from depot_server.auth import CurrentUser
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.access import readable_visibilities
from depot_server.logic.assets.convert import AssetDelivery, asset_from_orm, delivery_from_orm, to_db_visibility
from depot_server.logic.assets.service import AssetService


@dataclass
class AssetResult:
    info: AssetInfo
    created: bool


async def list_assets(user: CurrentUser, asset_type: str | None, visibility: Visibility | None,
                      item_id: UUID | None, search: str | None, deleted: bool, limit: int,
                      offset: int) -> AssetList:
    visibilities = readable_visibilities(user)
    if visibility is not None:
        visibilities &= {to_db_visibility(visibility)}
    rows, total = await AssetRepo.list_filtered(visibilities, asset_type, item_id, search, deleted, limit, offset)
    return AssetList(items=[await asset_from_orm(a) for a in rows], total=total, limit=limit, offset=offset)


async def upload_asset(service: AssetService, user: CurrentUser, chunks: AsyncIterator[bytes],
                       filename: str | None, asset_type: str, visibility: Visibility | None,
                       description: str | None, item_id: UUID | None) -> AssetResult:
    result = await service.upload(user, chunks, filename, asset_type, visibility, description, item_id)
    return AssetResult(await asset_from_orm(result.asset), result.created)


async def add_external_asset(service: AssetService, user: CurrentUser, payload: ExternalAssetCreate) -> AssetResult:
    result = await service.add_external(user, payload.url, payload.asset_type, payload.visibility,
                                        payload.description, payload.item_id)
    return AssetResult(await asset_from_orm(result.asset), result.created)


async def get_asset_info(service: AssetService, user: CurrentUser, asset_id: UUID) -> AssetInfo:
    return await asset_from_orm(await service.get_readable(user, asset_id))


async def get_asset_delivery(service: AssetService, user: CurrentUser, asset_id: UUID) -> AssetDelivery:
    return delivery_from_orm(await service.get_readable(user, asset_id))


async def update_asset(service: AssetService, user: CurrentUser, asset_id: UUID, patch: AssetPatch) -> AssetInfo:
    """Only fields present in the patch are changed; `description: null` clears it."""
    if "description" in patch.model_fields_set:
        asset = await service.update(user, asset_id, description=patch.description,
                                     visibility=patch.visibility, asset_type=patch.asset_type)
    else:
        asset = await service.update(user, asset_id, visibility=patch.visibility, asset_type=patch.asset_type)
    return await asset_from_orm(asset)


async def replace_asset_file(service: AssetService, user: CurrentUser, asset_id: UUID,
                             chunks: AsyncIterator[bytes], filename: str | None) -> AssetInfo:
    return await asset_from_orm(await service.replace_file(user, asset_id, chunks, filename))


async def restore_asset_file(service: AssetService, user: CurrentUser, asset_id: UUID) -> AssetInfo:
    return await asset_from_orm(await service.restore_file(user, asset_id))


async def restore_asset(user: CurrentUser, asset_id: UUID) -> AssetInfo:
    return await asset_from_orm(await lifecycle.restore(user, asset_id))
