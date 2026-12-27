"""ORM -> API conversion for assets (API enums mirror the db enums by value)."""
from dataclasses import dataclass
from uuid import UUID

from depot_server.api2.models.asset import AssetInfo, PreviewStatus, Visibility
from depot_server.db2.models import Asset
from depot_server.db2.models.asset import enums as db_enums
from depot_server.logic.assets import lifecycle


@dataclass
class AssetDelivery:
    """What the HTTP layer needs to serve an asset's file or preview."""
    id: UUID
    uri: str
    mime_id: str | None
    hash_: str | None
    original_filename: str | None
    preview_uri: str | None
    preview_status: PreviewStatus


def to_db_visibility(visibility: str) -> db_enums.Visibility:
    return db_enums.Visibility(visibility)


def to_api_visibility(visibility: str) -> Visibility:
    return Visibility(visibility)


async def asset_from_orm(asset: Asset) -> AssetInfo:
    await asset.fetch_related("asset_type")
    external = asset.uri if asset.hash_ is None else None
    return AssetInfo(
        id=asset.id, asset_type=asset.asset_type.name, visibility=to_api_visibility(asset.visibility),
        mimetype=asset.mime_id, sha256=asset.hash_, size=asset.size,
        original_filename=asset.original_filename, description=asset.description,
        external_url=external, preview_status=PreviewStatus(asset.preview_status),
        reference_count=await lifecycle.reference_count(asset),
        has_replaced_file=asset.replaced_uri is not None, deleted_at=asset.deleted_at,
        created_at=asset.created_at, created_by=asset.created_by,
        updated_at=asset.updated_at, updated_by=asset.updated_by,
    )


def delivery_from_orm(asset: Asset) -> AssetDelivery:
    return AssetDelivery(
        id=asset.id, uri=asset.uri, mime_id=asset.mime_id, hash_=asset.hash_,
        original_filename=asset.original_filename, preview_uri=asset.preview_uri,
        preview_status=PreviewStatus(asset.preview_status),
    )
