"""Overlapping operations on one asset: no lost updates, no purge / sweep on stale data.

A second operation is injected at an await inside the first one. `_overlap` starts it as a task and gives it
time to run; if the first operation holds the dedup lock, it simply waits until that is released.
"""
import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo
from depot_server.db2.repository.item.item import ItemRepo
from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo
from depot_server.logic.assets import lifecycle, preview_hook
from depot_server.logic.assets.errors import AssetConflict, AssetNotFound, InvalidAssetRequest

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PDF2 = b"%PDF-1.4\nother\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 20


async def chunks(data):
    yield data


async def up(service, user, data=PDF, visibility=Visibility.MEMBER):
    return (await service.upload(user, chunks(data), "a.pdf", "gal", visibility, None, None)).asset


async def fresh(asset):
    return await AssetRepo.get_by_id(asset.id)


async def make_loc(asset=None):
    return await StorageLocationRepo.create(id=uuid4(), name="l", map_asset=asset)


@pytest.fixture
def hook_once(monkeypatch):
    """Run `action` once around the first call of an async function: after it (default) or before it."""
    def _hook(owner, name, action, before=False):
        real = getattr(owner, name)
        fired = []

        async def wrapper(*args, **kwargs):
            if before and not fired:
                fired.append(1)
                await action()
            result = await real(*args, **kwargs)
            if not before and not fired:
                fired.append(1)
                await action()
            return result
        monkeypatch.setattr(owner, name, wrapper)
        return fired
    return _hook


@pytest.fixture
def overlap():
    tasks = []

    def _overlap(coro_fn):
        async def start():
            tasks.append(asyncio.create_task(coro_fn()))
            await asyncio.sleep(0.05)
        return start
    _overlap.finish = lambda: asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), 5)
    return _overlap


# ---- lost updates ------------------------------------------------------

async def test_patch_during_replace_keeps_new_file(service, manager, hook_once, overlap):
    a = await up(service, manager)
    fired = hook_once(AssetTypeRepo, "get_by_name",
                      overlap(lambda: service.replace_file(manager, a.id, chunks(PDF2), "b.pdf")))
    patched = await service.update(manager, a.id, description="new", asset_type="datasheet")
    assert fired
    [replaced] = await overlap.finish()
    now = await fresh(a)
    assert now.hash_ == replaced.hash_ != a.hash_ and now.replaced_uri == a.uri
    assert now.description == "new" == patched.description
    assert service.storage.path_for(now.uri).exists()


async def test_replace_during_patch_keeps_metadata(service, manager, hook_once, overlap):
    a = await up(service, manager)
    fired = hook_once(preview_hook, "initial_preview_status",
                      overlap(lambda: service.update(manager, a.id, description="new")))
    await service.replace_file(manager, a.id, chunks(PDF2), "b.pdf")
    await overlap.finish()
    now = await fresh(a)
    assert fired and now.description == "new" and now.original_filename == "b.pdf"


async def test_link_does_not_revert_visibility(service, manager, make_item, hook_once, overlap):
    a, item = await up(service, manager), await make_item()
    fired = hook_once(ItemRepo, "get_by_id",
                      overlap(lambda: service.update(manager, a.id, visibility=Visibility.INTERNAL)))
    await lifecycle.link_item(manager, a.id, item.id)
    await overlap.finish()
    now = await fresh(a)
    assert fired and now.visibility == Visibility.INTERNAL and now.released_at is None


async def test_internal_and_location_map_exclude_each_other(service, manager, hook_once, overlap):
    a, loc = await up(service, manager), await make_loc()
    fired = hook_once(AssetRepo, "location_ids", overlap(lambda: lifecycle.set_location_map(loc, a.id)))
    try:
        await service.update(manager, a.id, visibility=Visibility.INTERNAL)
    except AssetConflict:
        pass
    await overlap.finish()
    mapped = await AssetRepo.location_ids(a.id) != []
    assert fired and not (mapped and (await fresh(a)).visibility == Visibility.INTERNAL)


async def test_location_map_change_releases_actual_previous_map(service, manager):
    a, b, c = await up(service, manager), await up(service, manager, PDF2), await up(service, manager, PNG)
    loc = await make_loc()
    await lifecycle.set_location_map(loc, a.id)
    stale = await StorageLocationRepo.get_by_id(loc.id)
    await lifecycle.set_location_map(loc, b.id)
    await lifecycle.set_location_map(stale, c.id)  # still believes the map is a
    assert (await fresh(b)).deleted_at is not None and (await fresh(c)).deleted_at is None


async def test_location_map_on_deleted_location(service, manager):
    a, loc = await up(service, manager), await make_loc()
    await StorageLocationRepo.delete_by_id(loc.id)
    with pytest.raises(AssetNotFound):
        await lifecycle.set_location_map(loc, a.id)
    assert (await fresh(a)).released_at is not None


async def _worker_sets_preview(asset_id):
    await Asset.filter(pk=asset_id).update(preview_status=PreviewStatus.READY, preview_uri="file://p")


@pytest.mark.parametrize("operation", ["update", "link", "unlink", "delete", "restore", "map"])
async def test_metadata_writes_never_touch_preview(service, manager, make_item, hook_once, operation):
    a, item, loc = await up(service, manager, PNG), await make_item(), await make_loc()
    if operation == "unlink":
        await lifecycle.link_item(manager, a.id, item.id)
    if operation == "restore":
        await lifecycle.delete(manager, a.id, force=False)
    owner, name = {
        "update": (AssetRepo, "location_ids"), "link": (ItemRepo, "get_by_id"),
        "unlink": (AssetRepo, "location_ids"), "delete": (AssetRepo, "location_ids"),
        "restore": (AssetRepo, "find_live_by_hash"), "map": (StorageLocationRepo, "save"),
    }[operation]
    fired = hook_once(owner, name, lambda: _worker_sets_preview(a.id))
    await {
        "update": lambda: service.update(manager, a.id, visibility=Visibility.INTERNAL),
        "link": lambda: lifecycle.link_item(manager, a.id, item.id),
        "unlink": lambda: lifecycle.unlink_item(manager, a.id, item.id),
        "delete": lambda: lifecycle.delete(manager, a.id, force=False),
        "restore": lambda: lifecycle.restore(manager, a.id),
        "map": lambda: lifecycle.set_location_map(loc, a.id),
    }[operation]()
    now = await fresh(a)
    assert fired and now.preview_status == PreviewStatus.READY and now.preview_uri == "file://p"


async def test_failed_link_keeps_grace_period(service, manager, make_item, monkeypatch):
    a, item = await up(service, manager), await make_item()

    async def boom(*_):
        raise RuntimeError("db down")
    monkeypatch.setattr(AssetRepo, "link_item", boom)
    with pytest.raises(RuntimeError):
        await lifecycle.link_item(manager, a.id, item.id)
    assert (await fresh(a)).released_at == a.released_at  # otherwise the sweep would never see it again


async def test_writes_update_audit_columns(service, manager):
    from depot_server.auth import CurrentUser
    a = await up(service, manager)
    other = CurrentUser(id="u9", permissions=manager.permissions)
    for operation in (lambda: service.update(other, a.id, description="x"),
                      lambda: service.replace_file(other, a.id, chunks(PDF2), "b.pdf"),
                      lambda: service.restore_file(other, a.id)):
        await Asset.filter(pk=a.id).update(updated_by="u1", updated_at=a.created_at)
        returned = await operation()
        now = await fresh(a)
        assert now.updated_by == "u9" == returned.updated_by and now.updated_at > a.created_at


# ---- purge / sweep on a stale list -------------------------------------

async def test_restore_during_purge_keeps_asset(service, manager, assets_cfg, hook_once):
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    later = (await fresh(a)).deleted_at + timedelta(days=31)
    fired = hook_once(AssetRepo, "list_binned_before", lambda: lifecycle.restore(manager, a.id))
    assert await lifecycle.purge_bin(service.storage, assets_cfg, now=later) == 0
    now = await fresh(a)
    assert fired and now is not None and now.deleted_at is None
    assert service.storage.path_for(now.uri).exists()


async def test_restore_file_during_purge_keeps_both_files(service, manager, assets_cfg, hook_once):
    a = await up(service, manager)
    r = await service.replace_file(manager, a.id, chunks(PDF2), "b.pdf")
    later = r.replaced_at + timedelta(days=31)
    fired = hook_once(AssetRepo, "list_replaced_before", lambda: service.restore_file(manager, a.id))
    await lifecycle.purge_bin(service.storage, assets_cfg, now=later)
    now = await fresh(a)
    assert fired and now.uri == a.uri and now.replaced_uri == r.uri
    assert service.storage.path_for(now.uri).exists() and service.storage.path_for(now.replaced_uri).exists()


async def test_restore_file_after_replaced_file_was_purged(service, manager, assets_cfg, hook_once):
    a = await up(service, manager)
    r = await service.replace_file(manager, a.id, chunks(PDF2), "b.pdf")
    later = r.replaced_at + timedelta(days=31)
    fired = hook_once(AssetRepo, "find_live_by_hash",
                      lambda: lifecycle.purge_bin(service.storage, assets_cfg, now=later))
    with pytest.raises(InvalidAssetRequest):
        await service.restore_file(manager, a.id)
    now = await fresh(a)
    assert fired and now.uri == r.uri and now.replaced_uri is None
    assert service.storage.path_for(now.uri).exists()


async def test_restore_after_row_was_purged(service, manager, assets_cfg, hook_once):
    a = await up(service, manager)
    await lifecycle.delete(manager, a.id, force=False)
    later = (await fresh(a)).deleted_at + timedelta(days=31)
    fired = hook_once(AssetRepo, "find_live_by_hash",
                      lambda: lifecycle.purge_bin(service.storage, assets_cfg, now=later))
    with pytest.raises(AssetNotFound):
        await lifecycle.restore(manager, a.id)
    assert fired and await fresh(a) is None


async def test_sweep_skips_asset_linked_after_reference_check(service, manager, assets_cfg, make_item, hook_once):
    a, item = await up(service, manager), await make_item()
    fired = hook_once(AssetRepo, "location_ids", lambda: lifecycle.link_item(manager, a.id, item.id))
    later = a.released_at + timedelta(hours=25)
    assert await lifecycle.sweep_unreferenced(assets_cfg, now=later) == 0
    now = await fresh(a)
    assert fired and now.deleted_at is None and now.released_at is None
