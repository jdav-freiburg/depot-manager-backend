from collections.abc import AsyncIterator, Iterable
from datetime import datetime
from datetime import timedelta
from uuid import UUID
from uuid import uuid4

import pytest

from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset, StorageLocation
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.errors import AssetConflict, AssetNotFound, InvalidAssetRequest
from depot_server.logic.assets.service import AssetService

from .conftest import MakeItem

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PDF2 = b"%PDF-1.4\nother\n%%EOF"


async def chunks(parts: Iterable[bytes]) -> AsyncIterator[bytes]:
    for p in parts:
        yield p


async def up(service: AssetService, user: CurrentUser, data: bytes = PDF,
             visibility: Visibility = Visibility.MEMBER) -> Asset:
    return (await service.upload(user, chunks([data]), "a.pdf", "gal", visibility, None, None)).asset


async def fresh_or_none(asset: Asset) -> Asset | None:
    return await AssetRepo.get_by_id(asset.id)


async def fresh(asset: Asset) -> Asset:
    row = await fresh_or_none(asset)
    assert row is not None
    return row


async def make_loc(asset: Asset | None = None) -> StorageLocation:
    return await StorageLocationRepo.create(id=uuid4(), name="l", map_asset=asset)


async def test_link_is_idempotent(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a, item = await up(service, manager), await make_item()
    await lifecycle.link_item(manager, a.id, item.id)
    await lifecycle.link_item(manager, a.id, item.id)
    assert await lifecycle.reference_count(await fresh(a)) == 1
    assert (await fresh(a)).released_at is None


async def test_link_missing_item_or_asset(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a = await up(service, manager)
    with pytest.raises(AssetNotFound):
        await lifecycle.link_item(manager, a.id, uuid4())
    with pytest.raises(AssetNotFound):
        await lifecycle.link_item(manager, uuid4(), (await make_item()).id)


async def test_unlink_last_reference_bins(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a, item = await up(service, manager), await make_item()
    await lifecycle.link_item(manager, a.id, item.id)
    await lifecycle.unlink_item(manager, a.id, item.id)
    assert (await fresh(a)).deleted_at is not None


async def test_unlink_keeps_asset_with_other_references(service: AssetService, manager: CurrentUser,
                                                        make_item: MakeItem) -> None:
    a, i1, i2 = await up(service, manager), await make_item(), await make_item()
    await lifecycle.link_item(manager, a.id, i1.id)
    await lifecycle.link_item(manager, a.id, i2.id)
    await lifecycle.unlink_item(manager, a.id, i1.id)
    assert (await fresh(a)).deleted_at is None
    assert await lifecycle.reference_count(await fresh(a)) == 1


async def test_release_item_references(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a, b, item = await up(service, manager), await up(service, manager, PDF2), await make_item()
    other = await make_item()
    await lifecycle.link_item(manager, a.id, item.id)
    await lifecycle.link_item(manager, b.id, item.id)
    await lifecycle.link_item(manager, b.id, other.id)
    await lifecycle.release_item_references(item.id)
    assert (await fresh(a)).deleted_at is not None
    assert (await fresh(b)).deleted_at is None


async def test_location_map_counts_as_reference(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    loc = await make_loc()
    await lifecycle.set_location_map(loc, a.id)
    assert await lifecycle.reference_count(await fresh(a)) == 1
    await lifecycle.release_if_unreferenced(await fresh(a))
    assert (await fresh(a)).deleted_at is None


async def test_set_location_map_rejects_internal_and_binned(service: AssetService, manager: CurrentUser) -> None:
    internal = await up(service, manager, visibility=Visibility.INTERNAL)
    binned = await up(service, manager, PDF2)
    await lifecycle.delete(manager, binned.id, force=False)
    loc = await make_loc()
    for aid in (internal.id, binned.id, uuid4()):
        with pytest.raises(InvalidAssetRequest):
            await lifecycle.set_location_map(loc, aid)


async def test_set_location_map_releases_previous(service: AssetService, manager: CurrentUser) -> None:
    a, b = await up(service, manager), await up(service, manager, PDF2)
    loc = await make_loc()
    await lifecycle.set_location_map(loc, a.id)
    await lifecycle.set_location_map(loc, b.id)
    assert (await fresh(a)).deleted_at is not None and (await fresh(b)).deleted_at is None
    await lifecycle.set_location_map(loc, None)
    assert (await fresh(b)).deleted_at is not None
    assert (await StorageLocationRepo.get_by_id(loc.id)).map_asset_id is None


async def test_delete_referenced_conflicts_unless_force(service: AssetService, manager: CurrentUser,
                                                        make_item: MakeItem) -> None:
    a, item = await up(service, manager), await make_item()
    loc = await make_loc()
    await lifecycle.link_item(manager, a.id, item.id)
    await lifecycle.set_location_map(loc, a.id)
    with pytest.raises(AssetConflict) as e:
        await lifecycle.delete(manager, a.id, force=False)
    assert str(item.id) in e.value.detail and str(loc.id) in e.value.detail
    assert (await fresh(a)).deleted_at is None
    await lifecycle.delete(manager, a.id, force=True)
    assert (await fresh(a)).deleted_at is not None
    assert await AssetRepo.item_ids(a.id) == [] and await AssetRepo.location_ids(a.id) == []


async def test_delete_unreferenced_bins_and_binned_is_not_found(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    assert (await fresh(a)).deleted_at is not None
    with pytest.raises(AssetNotFound):
        await lifecycle.delete(manager, a.id, force=False)


async def test_restore_resets_grace(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    r = await lifecycle.restore(manager, a.id)
    assert r.deleted_at is None and r.released_at is not None
    assert r.released_at > a.created_at


async def test_restore_not_binned_invalid(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    with pytest.raises(InvalidAssetRequest):
        await lifecycle.restore(manager, a.id)


async def test_restore_conflicts_with_live_duplicate(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    b = await up(service, manager)
    assert b.id != a.id
    with pytest.raises(AssetConflict) as e:
        await lifecycle.restore(manager, a.id)
    assert e.value.existing_id == b.id


async def test_sweep_bins_only_after_grace(service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig,
                                           make_item: MakeItem) -> None:
    a, b, item = await up(service, manager), await up(service, manager, PDF2), await make_item()
    await lifecycle.link_item(manager, b.id, item.id)
    base = (await fresh(a)).released_at
    assert await lifecycle.sweep_unreferenced(assets_cfg, now=base + timedelta(hours=23)) == 0
    assert await lifecycle.sweep_unreferenced(assets_cfg, now=base + timedelta(hours=25)) == 1
    assert (await fresh(a)).deleted_at is not None and (await fresh(b)).deleted_at is None


async def test_purge_removes_files_and_row_after_retention(service: AssetService, manager: CurrentUser,
                                                           assets_cfg: AssetsConfig) -> None:
    from pathlib import Path
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    binned = (await fresh(a)).deleted_at
    storage = service.storage
    assert await lifecycle.purge_bin(storage, assets_cfg, now=binned + timedelta(days=29)) == 0
    assert await fresh_or_none(a) is not None
    assert await lifecycle.purge_bin(storage, assets_cfg, now=binned + timedelta(days=31)) == 1
    assert await fresh_or_none(a) is None
    assert [p for p in Path(assets_cfg.storage_path).rglob("*") if p.is_file()] == []


async def test_purge_drops_old_replaced_file_on_live_asset(service: AssetService, manager: CurrentUser,
                                                           assets_cfg: AssetsConfig) -> None:
    a = await up(service, manager)
    await service.replace_file(manager, a.id, chunks([PDF2]), "b.pdf")
    cur = await fresh(a)
    old_path = service.storage.path_for(cur.replaced_uri)
    assert old_path.exists()
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=cur.replaced_at + timedelta(days=29)) == 0
    assert old_path.exists()
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=cur.replaced_at + timedelta(days=31)) == 0
    after = await fresh(a)
    assert not old_path.exists() and after.replaced_uri is None and after.replaced_hash is None
    assert service.storage.path_for(after.uri).exists()


async def test_list_total_excludes_internal_for_member(service: AssetService, manager: CurrentUser,
                                                       member: CurrentUser) -> None:
    from depot_server.logic.assets.access import readable_visibilities
    await up(service, manager, visibility=Visibility.MEMBER)
    await up(service, manager, PDF2, visibility=Visibility.INTERNAL)
    rows, total = await AssetRepo.list_filtered(readable_visibilities(member), None, None, None, False, 10, 0)
    assert total == 1 and len(rows) == 1
    rows, total = await AssetRepo.list_filtered(readable_visibilities(manager), None, None, None, False, 1, 0)
    assert total == 2 and len(rows) == 1


async def test_list_filters(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a, b = await up(service, manager), await up(service, manager, PDF2)
    item = await make_item()
    await lifecycle.link_item(manager, a.id, item.id)
    vis = {Visibility.MEMBER, Visibility.INTERNAL}
    rows, _ = await AssetRepo.list_filtered(vis, None, item.id, None, False, 10, 0)
    assert [r.id for r in rows] == [a.id]
    rows, _ = await AssetRepo.list_filtered(vis, "gal", None, "a.pdf", False, 10, 0)
    assert len(rows) == 2
    rows, _ = await AssetRepo.list_filtered(vis, "nope", None, None, False, 10, 0)
    assert rows == []
    await lifecycle.delete(manager, b.id, force=False)
    rows, total = await AssetRepo.list_filtered(vis, None, None, None, True, 10, 0)
    assert [r.id for r in rows] == [b.id] and total == 1


async def test_purge_isolates_file_delete_failure(service: AssetService, manager: CurrentUser,
                                                  assets_cfg: AssetsConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b = await up(service, manager), await up(service, manager, PDF2)
    await lifecycle.delete(manager, a.id, force=False)
    await lifecycle.delete(manager, b.id, force=False)
    real = service.storage.delete_asset

    def flaky(asset_id: UUID) -> None:
        if asset_id == a.id:
            raise OSError("boom")
        real(asset_id)
    monkeypatch.setattr(service.storage, "delete_asset", flaky)
    later = (await fresh(a)).deleted_at + timedelta(days=31)
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=later) == 2
    assert await fresh_or_none(a) is None and await fresh_or_none(b) is None


async def test_purge_row_delete_failure_keeps_files(service: AssetService, manager: CurrentUser,
                                                    assets_cfg: AssetsConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b = await up(service, manager), await up(service, manager, PDF2)
    await lifecycle.delete(manager, a.id, force=False)
    await lifecycle.delete(manager, b.id, force=False)
    a_path = service.storage.path_for((await fresh(a)).uri)
    real = AssetRepo.delete_binned

    async def flaky(asset_id: UUID, cutoff: datetime) -> bool:
        if asset_id == a.id:
            raise RuntimeError("db down")
        return await real(asset_id, cutoff)
    monkeypatch.setattr(AssetRepo, "delete_binned", flaky)
    later = (await fresh(a)).deleted_at + timedelta(days=31)
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=later) == 1
    assert a_path.exists() and await fresh_or_none(a) is not None and await fresh_or_none(b) is None


async def test_sweep_skips_asset_linked_after_listing(service: AssetService, manager: CurrentUser,
                                                      assets_cfg: AssetsConfig, make_item: MakeItem) -> None:
    a, item = await up(service, manager), await make_item()
    base = (await fresh(a)).released_at
    real = AssetRepo.list_released_before

    async def list_then_link(cutoff: datetime) -> list[Asset]:
        rows = await real(cutoff)
        await lifecycle.link_item(manager, a.id, item.id)
        return rows
    import pytest as _p
    mp = _p.MonkeyPatch()
    mp.setattr(AssetRepo, "list_released_before", list_then_link)
    try:
        assert await lifecycle.sweep_unreferenced(assets_cfg, now=base + timedelta(hours=25)) == 0
    finally:
        mp.undo()
    assert (await fresh(a)).deleted_at is None and (await fresh(a)).released_at is None


async def test_unlink_never_linked_item_keeps_asset(
        service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a, item = await up(service, manager), await make_item()
    await lifecycle.unlink_item(manager, a.id, item.id)
    now = await fresh(a)
    assert now.deleted_at is None and now.released_at == a.released_at


async def test_purge_removes_whole_asset_directory(service: AssetService, manager: CurrentUser,
                                                   assets_cfg: AssetsConfig) -> None:
    a, live = await up(service, manager), await up(service, manager, PDF2)
    asset_dir = service.storage.path_for(a.uri).parent
    (asset_dir / "preview-old.webp").write_bytes(b"x")  # leftover that no column points at
    await lifecycle.delete(manager, a.id, force=False)
    later = (await fresh(a)).deleted_at + timedelta(days=31)
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=later) == 1
    assert not asset_dir.exists() and service.storage.path_for(live.uri).exists()
