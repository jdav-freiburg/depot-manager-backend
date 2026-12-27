from datetime import datetime
from typing import Any, cast
from uuid import UUID

from tortoise.expressions import Q

from depot_server.db2.models import Asset, Item, StorageLocation
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from depot_server.db2.repository.base import BaseRepo


class AssetRepo(BaseRepo):
    Db_type = Asset

    @classmethod
    async def get_live(cls, asset_id: UUID) -> Asset | None:
        return await cls.Db_type.get_or_none(pk=asset_id, deleted_at=None)

    @classmethod
    async def get_any(cls, asset_id: UUID) -> Asset | None:
        return await cls.Db_type.get_or_none(pk=asset_id)

    @classmethod
    async def find_live_by_hash(cls, sha256: str) -> Asset | None:
        return await cls.Db_type.filter(hash_=sha256, deleted_at=None).first()

    @classmethod
    async def find_live_by_uri(cls, uri: str) -> Asset | None:
        return await cls.Db_type.filter(uri=uri, deleted_at=None).first()

    # ---- narrow, conditional writes ----------------------------------
    # Only the given columns are written, and only if the row still matches: a full-row save of a stale object
    # would revert concurrent changes (other requests, or the worker owning preview_status / preview_uri).

    @classmethod
    async def update_live(cls, asset: Asset, conditions: dict[str, Any] | None = None, **values: Any) -> bool:
        """Write `values` if the asset is live and matches `conditions`; mirror them onto `asset` on success."""
        updated = await Asset.filter(pk=asset.id, deleted_at=None, **(conditions or {})).update(**values)
        if updated:
            for name, value in values.items():
                setattr(asset, name, value)
        return bool(updated)

    @classmethod
    async def set_preview_if_hash(cls, asset_id: UUID, sha256: str, status: PreviewStatus,
                                  uri: str | None) -> bool:
        """Worker write of preview_status / preview_uri; only if the asset is live and still has file `sha256`."""
        return bool(await Asset.filter(pk=asset_id, deleted_at=None, hash_=sha256).update(
            preview_status=status, preview_uri=uri))

    @classmethod
    async def restore_binned(cls, asset: Asset, released_at: datetime | None) -> bool:
        """Take a binned asset out of the bin; False if it is not binned (anymore), e.g. purged meanwhile."""
        updated = await Asset.filter(pk=asset.id, deleted_at__not_isnull=True).update(
            deleted_at=None, released_at=released_at)
        if updated:
            asset.deleted_at, asset.released_at = None, released_at
        return bool(updated)

    @classmethod
    async def bin_released(cls, asset_id: UUID, now: datetime, cutoff: datetime) -> bool:
        """Bin a live asset whose grace period started before `cutoff` (sweep)."""
        return bool(await Asset.filter(pk=asset_id, deleted_at=None, released_at__lt=cutoff).update(deleted_at=now))

    @classmethod
    async def delete_binned(cls, asset_id: UUID, cutoff: datetime) -> bool:
        """Delete the row if it is still binned since before `cutoff` (purge)."""
        return bool(await Asset.filter(pk=asset_id, deleted_at__lt=cutoff).delete())

    @classmethod
    async def clear_replaced(cls, asset_id: UUID, replaced_uri: str, cutoff: datetime) -> bool:
        """Forget the replaced file if it is still `replaced_uri` and older than `cutoff` (purge)."""
        return bool(await Asset.filter(pk=asset_id, replaced_uri=replaced_uri, replaced_at__lt=cutoff).update(
            replaced_uri=None, replaced_hash=None, replaced_mime=None, replaced_filename=None,
            replaced_size=None, replaced_at=None))

    # ---- references ----------------------------------------------------

    @classmethod
    async def item_ids(cls, asset_id: UUID) -> list[UUID]:
        return cast(list[UUID], await Item.filter(assets__id=asset_id).values_list("id", flat=True))

    @classmethod
    async def location_ids(cls, asset_id: UUID) -> list[UUID]:
        return cast(list[UUID], await StorageLocation.filter(map_asset_id=asset_id).values_list("id", flat=True))

    @classmethod
    async def link_item(cls, asset: Asset, item: Item) -> None:
        await item.assets.add(asset)

    @classmethod
    async def unlink_item(cls, asset: Asset, item: Item) -> None:
        await item.assets.remove(asset)

    @classmethod
    async def unlink_all(cls, asset_id: UUID) -> None:
        """Remove every item link and clear every storage location map pointing at the asset."""
        asset = await cls.Db_type.get(pk=asset_id)
        for item in await Item.filter(assets__id=asset_id):
            await item.assets.remove(asset)
        await StorageLocation.filter(map_asset_id=asset_id).update(map_asset_id=None)

    @classmethod
    async def item_asset_ids(cls, item_id: UUID) -> list[UUID]:
        return cast(list[UUID], await Asset.filter(items__id=item_id).values_list("id", flat=True))

    # ---- queries -------------------------------------------------------

    @classmethod
    async def list_filtered(cls, visibilities: set[Visibility], asset_type: str | None,
                            item_id: UUID | None, search: str | None, deleted: bool,
                            limit: int, offset: int) -> tuple[list[Asset], int]:
        """Total is counted after the visibility filter (never leaks internal asset counts)."""
        if not visibilities:
            return [], 0
        qs = Asset.filter(visibility__in=list(visibilities))
        qs = qs.filter(deleted_at__isnull=not deleted)
        if asset_type is not None:
            qs = qs.filter(asset_type__name=asset_type)
        if item_id is not None:
            qs = qs.filter(items__id=item_id)
        if search:
            qs = qs.filter(Q(description__icontains=search) | Q(original_filename__icontains=search))
        total = await qs.count()
        rows = await qs.order_by("-created_at", "id").offset(offset).limit(limit)
        return rows, total

    @classmethod
    async def list_released_before(cls, cutoff: datetime) -> list[Asset]:
        return await Asset.filter(deleted_at=None, released_at__lt=cutoff)

    @classmethod
    async def list_binned_before(cls, cutoff: datetime) -> list[Asset]:
        return await Asset.filter(deleted_at__lt=cutoff)

    @classmethod
    async def list_replaced_before(cls, cutoff: datetime) -> list[Asset]:
        return await Asset.filter(deleted_at=None, replaced_uri__not_isnull=True, replaced_at__lt=cutoff)
