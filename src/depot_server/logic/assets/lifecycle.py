"""Asset lifecycle: references (computed, never stored), link / unlink, bin, restore, sweep, purge."""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset, StorageLocation
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.item.item import ItemRepo
from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo
from depot_server.logic.assets.access import can_read
from depot_server.logic.assets.errors import AssetConflict, AssetNotFound, InvalidAssetRequest
from depot_server.logic.assets.locking import dedup_lock
from depot_server.logic.assets.storage import LocalStorage

_logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _readable_live(user: CurrentUser, asset_id: UUID) -> Asset:
    asset = await AssetRepo.get_live(asset_id)
    if asset is None or not can_read(user, asset):
        raise AssetNotFound(str(asset_id))
    return asset


async def reference_count(asset: Asset) -> int:
    return len(await AssetRepo.item_ids(asset.id)) + len(await AssetRepo.location_ids(asset.id))


# Read-modify-write sequences run under dedup_lock() and re-read inside it. The lock is not re-entrant:
# public functions take it, the `*_locked` variants expect the caller to hold it (e.g. AssetService.upload).


@asynccontextmanager
async def _claimed(asset: Asset) -> AsyncIterator[None]:
    """Clear `released_at` before a reference is added, so a sweep (possibly in another process) cannot bin
    the asset in between; restored if adding the reference fails, so the grace period still runs out."""
    previous = asset.released_at
    if not await AssetRepo.update_live(asset, released_at=None):
        raise AssetNotFound(str(asset.id))
    try:
        yield
    except BaseException:
        if previous is not None:
            await AssetRepo.update_live(asset, released_at=previous)
        raise


async def link_item(user: CurrentUser, asset_id: UUID, item_id: UUID) -> None:
    async with dedup_lock():
        await link_item_locked(user, asset_id, item_id)


async def link_item_locked(user: CurrentUser, asset_id: UUID, item_id: UUID) -> None:
    asset = await _readable_live(user, asset_id)
    item = await ItemRepo.get_by_id(item_id)
    if item is None:
        raise AssetNotFound(f"item {item_id}")
    async with _claimed(asset):
        await AssetRepo.link_item(asset, item)  # idempotent


async def unlink_item(user: CurrentUser, asset_id: UUID, item_id: UUID) -> None:
    async with dedup_lock():
        asset = await _readable_live(user, asset_id)
        item = await ItemRepo.get_by_id(item_id)
        if item is None:
            raise AssetNotFound(f"item {item_id}")
        if item_id not in await AssetRepo.item_ids(asset.id):
            return  # never linked: nothing released, a fresh upload keeps its grace period
        await AssetRepo.unlink_item(asset, item)
        await release_if_unreferenced_locked(asset)


async def release_if_unreferenced(asset: Asset) -> None:
    """No reference left -> bin immediately. No-op for binned or still referenced assets."""
    async with dedup_lock():
        await release_if_unreferenced_locked(asset)


async def release_if_unreferenced_locked(asset: Asset) -> None:
    fresh = await AssetRepo.get_live(asset.id)
    if fresh is None or await reference_count(fresh) > 0:
        return
    now = _now()
    await AssetRepo.update_live(fresh, released_at=now, deleted_at=now)


async def release_item_references(item_id: UUID) -> None:
    """Call when an item is deleted: unlink all its assets, binning those left without references."""
    async with dedup_lock():
        item = await ItemRepo.get_by_id(item_id)
        if item is None:
            return
        for asset_id in await AssetRepo.item_asset_ids(item_id):
            asset = await AssetRepo.get_any(asset_id)
            if asset is None:
                continue
            await AssetRepo.unlink_item(asset, item)
            await release_if_unreferenced_locked(asset)


async def require_map_asset(asset_id: UUID) -> Asset:
    """A storage location map must be live and visible to every member."""
    asset = await AssetRepo.get_live(asset_id)
    if asset is None:
        raise InvalidAssetRequest(f"map asset {asset_id} does not exist")
    if asset.visibility != Visibility.MEMBER:
        raise InvalidAssetRequest("map asset must have visibility member")
    return asset


async def set_location_map(location: StorageLocation, asset_id: UUID | None) -> None:
    """Save `location` with the given map asset and release the previous one.

    Saves the whole location row (callers apply their other changes to `location` first).
    """
    async with dedup_lock():
        current = await StorageLocationRepo.get_by_id(location.pk)  # the actual previous map, not a stale one
        if current is None:
            raise AssetNotFound(f"storage location {location.pk}")
        old_id = current.map_asset_id
        new = await require_map_asset(asset_id) if asset_id is not None else None
        location.map_asset = new
        if new is None:
            await StorageLocationRepo.save(location)
        else:
            async with _claimed(new):
                await StorageLocationRepo.save(location)
        if old_id is not None and old_id != asset_id:
            old = await AssetRepo.get_live(old_id)
            if old is not None:
                await release_if_unreferenced_locked(old)


async def delete(user: CurrentUser, asset_id: UUID, force: bool) -> None:
    async with dedup_lock():
        asset = await _readable_live(user, asset_id)
        items, locations = await AssetRepo.item_ids(asset.id), await AssetRepo.location_ids(asset.id)
        if (items or locations) and not force:
            raise AssetConflict(
                None,
                f"asset {asset.id} is referenced by items {[str(i) for i in items]} "
                f"and storage locations {[str(i) for i in locations]}",
            )
        if items or locations:
            await AssetRepo.unlink_all(asset.id)
        now = _now()
        if not await AssetRepo.update_live(asset, released_at=now, deleted_at=now):
            raise AssetNotFound(str(asset_id))


async def restore(user: CurrentUser, asset_id: UUID) -> Asset:
    async with dedup_lock():
        asset = await AssetRepo.get_any(asset_id)
        if asset is None or not can_read(user, asset):
            raise AssetNotFound(str(asset_id))
        if asset.deleted_at is None:
            raise InvalidAssetRequest("asset is not in the bin")
        if asset.hash_ is not None:
            other = await AssetRepo.find_live_by_hash(asset.hash_)
        else:
            other = await AssetRepo.find_live_by_uri(asset.uri)
        if other is not None and other.id != asset.id:
            if not can_read(user, other):
                raise AssetConflict(None, "restore rejected")
            raise AssetConflict(other.id, f"identical asset {other.id} already exists")
        released_at = _now() if await reference_count(asset) == 0 else None
        if not await AssetRepo.restore_binned(asset, released_at):
            raise AssetNotFound(str(asset_id))  # purged meanwhile
        return asset


async def sweep_unreferenced(cfg: AssetsConfig, now: datetime | None = None) -> int:
    """Bin assets unreferenced for longer than the grace period. May run in another process (Step B):
    the bin write is conditional, and adding a reference clears `released_at` first (see `_claimed`)."""
    now = now or _now()
    cutoff = now - timedelta(hours=cfg.unreferenced_grace_hours)
    count = 0
    for stale in await AssetRepo.list_released_before(cutoff):
        try:
            if await reference_count(stale) > 0:
                continue
            if await AssetRepo.bin_released(stale.id, now, cutoff):
                count += 1
        except Exception:
            _logger.exception("sweep failed for asset %s", stale.id)
    return count


def _delete_file(storage: LocalStorage, uri: str | None) -> None:
    if uri and uri.startswith("file://"):
        storage.delete(uri)


async def purge_bin(storage: LocalStorage, cfg: AssetsConfig, now: datetime | None = None) -> int:
    """Row first, then files: a leftover file is harmless, a row without files is not.

    May run in another process (Step B), so every write is conditional on the state the list was built from:
    a restore in between makes it a no-op for that asset.
    """
    now = now or _now()
    cutoff = now - timedelta(days=cfg.bin_retention_days)
    purged = 0
    for asset in await AssetRepo.list_binned_before(cutoff):
        try:
            if not await AssetRepo.delete_binned(asset.id, cutoff):
                continue  # restored (or purged) meanwhile
        except Exception:
            _logger.exception("purge: deleting row of asset %s failed", asset.id)
            continue
        purged += 1
        try:
            storage.delete_asset(asset.id)
        except Exception:
            _logger.exception("purge: deleting files of asset %s failed", asset.id)
    for asset in await AssetRepo.list_replaced_before(cutoff):
        old = asset.replaced_uri
        try:
            if old is not None and await AssetRepo.clear_replaced(asset.id, old, cutoff):
                _delete_file(storage, old)
        except Exception:
            _logger.exception("purge: dropping replaced file %s of asset %s failed", old, asset.id)
    return purged
