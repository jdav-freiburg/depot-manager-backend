from collections.abc import AsyncIterator, Iterable
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from uuid import uuid4

import pytest

from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic.assets import preview_hook
from depot_server.logic.assets.errors import (
    AssetConflict, AssetNotFound, FileTooLarge, InvalidAssetRequest, UnsupportedMediaType,
)
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.service import UploadResult
from depot_server.logic.assets.storage import LocalStorage

from .conftest import MakeItem

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PDF2 = b"%PDF-1.4\nother\n%%EOF"
PDF3 = b"%PDF-1.4\nthird\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 20
PNG2 = PNG + b"x"


async def chunks(parts: Iterable[bytes]) -> AsyncIterator[bytes]:
    for p in parts:
        yield p


def files_on_disk(cfg: AssetsConfig) -> list[Path]:
    from pathlib import Path
    return [p for p in Path(cfg.storage_path).rglob("*") if p.is_file()]


async def up(service: AssetService, user: CurrentUser, data: bytes = PDF, atype: str = "gal",
             visibility: Visibility | None = None, name: str = "a.pdf") -> UploadResult:
    return await service.upload(user, chunks([data]), name, atype, visibility, None, None)


async def test_upload_creates_asset_with_type_default_visibility(service: AssetService, manager: CurrentUser) -> None:
    r = await service.upload(manager, chunks([PDF]), "manual.pdf", "inspection_instruction", None, None, None)
    assert r.created and r.asset.visibility == "internal" and r.asset.mime_id == "application/pdf"
    assert r.asset.released_at == r.asset.created_at and r.asset.deleted_at is None
    assert r.asset.created_by == "u1" == r.asset.updated_by
    assert r.asset.original_filename == "manual.pdf" and r.asset.size == len(PDF)
    assert r.asset.uri == f"file://{r.asset.id}/{r.asset.hash_}"


async def test_upload_duplicate_returns_existing(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig) -> None:
    a = await up(service, manager)
    b = await up(service, manager, name="other.pdf")
    assert a.created and not b.created and a.asset.id == b.asset.id
    assert len(files_on_disk(assets_cfg)) == 1


async def test_upload_duplicate_internal_over_member_conflicts(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager, visibility=Visibility.MEMBER)
    with pytest.raises(AssetConflict) as e:
        await up(service, manager, visibility=Visibility.INTERNAL)
    assert e.value.existing_id == a.asset.id
    again = await AssetRepo.get_by_id(a.asset.id)
    assert again.visibility == "member"


async def test_upload_duplicate_member_over_internal_reuses(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager, visibility=Visibility.INTERNAL)
    b = await up(service, manager, visibility=Visibility.MEMBER)
    assert not b.created and b.asset.id == a.asset.id and b.asset.visibility == "internal"


async def test_upload_duplicate_unreadable_does_not_leak(service: AssetService, manager: CurrentUser,
                                                         member: CurrentUser) -> None:
    a = await up(service, manager, visibility=Visibility.INTERNAL)
    with pytest.raises(AssetConflict) as e:
        await up(service, member, visibility=Visibility.MEMBER)
    assert e.value.existing_id is None and e.value.detail == "upload rejected"
    assert "identical" not in e.value.detail and str(a.asset.id) not in e.value.detail


async def test_upload_dedup_ignores_binned(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    a.asset.deleted_at = datetime.now(timezone.utc)
    await AssetRepo.save(a.asset)
    b = await up(service, manager)
    assert b.created and b.asset.id != a.asset.id


async def test_upload_rejects_mismatched_content(service: AssetService, manager: CurrentUser) -> None:
    with pytest.raises(UnsupportedMediaType):
        await service.upload(manager, chunks([b"MZ\x90\x00" + b"\x00" * 60]), "x.pdf", "gal", None, None, None)
    assert await AssetRepo.get_all() == []


async def test_upload_too_large_leaves_nothing(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig) -> None:
    cfg = assets_cfg.model_copy(update={"max_upload_mb": 0})
    svc = AssetService(LocalStorage(cfg.storage_path), cfg)
    with pytest.raises(FileTooLarge):
        await svc.upload(manager, chunks([PDF]), "a.pdf", "gal", None, None, None)
    assert await AssetRepo.get_all() == []
    assert files_on_disk(cfg) == []


async def test_upload_unknown_type_rejected(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig) -> None:
    with pytest.raises(InvalidAssetRequest):
        await up(service, manager, atype="nope")
    assert files_on_disk(assets_cfg) == []


def _record(calls: list[tuple[UUID, str]]) -> Callable[[UUID, str], Awaitable[None]]:
    async def fake(i: UUID, h: str) -> None:
        calls.append((i, h))

    return fake


async def test_upload_previewable_sets_pending_and_schedules(service: AssetService, manager: CurrentUser,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[UUID, str]] = []
    monkeypatch.setattr(preview_hook, "schedule_preview", _record(calls))
    r = await up(service, manager, data=PNG, name="a.png")
    assert r.asset.preview_status == PreviewStatus.PENDING and calls == [(r.asset.id, r.asset.hash_)]
    d = await up(service, manager, data=PNG)  # dedup: no hook
    assert not d.created and len(calls) == 1
    p = await up(service, manager)  # pdf: no preview
    assert p.asset.preview_status == PreviewStatus.NONE and len(calls) == 1


async def test_external_rejects_non_http(service: AssetService, manager: CurrentUser) -> None:
    for url in ("file:///etc/passwd", "javascript:alert(1)", "http://", "nonsense"):
        with pytest.raises(InvalidAssetRequest):
            await service.add_external(manager, url, "gal", None, None, None)


async def test_external_dedup_by_url(service: AssetService, manager: CurrentUser) -> None:
    a = await service.add_external(manager, "https://example.org/x.pdf", "gal", None, "d", None)
    b = await service.add_external(manager, "https://example.org/x.pdf", "gal", None, None, None)
    assert a.created and not b.created and a.asset.id == b.asset.id
    assert a.asset.hash_ is None and a.asset.mime_id is None and a.asset.released_at is not None


async def test_get_readable_hides_internal_from_member(service: AssetService, manager: CurrentUser,
                                                       member: CurrentUser) -> None:
    a = await up(service, manager, visibility=Visibility.INTERNAL)
    assert (await service.get_readable(manager, a.asset.id)).id == a.asset.id
    with pytest.raises(AssetNotFound):
        await service.get_readable(member, a.asset.id)


async def test_get_readable_hides_binned_and_missing(service: AssetService, manager: CurrentUser) -> None:
    a = await up(service, manager)
    a.asset.deleted_at = datetime.now(timezone.utc)
    await AssetRepo.save(a.asset)
    with pytest.raises(AssetNotFound):
        await service.get_readable(manager, a.asset.id)
    with pytest.raises(AssetNotFound):
        await service.get_readable(manager, uuid4())


async def test_update_metadata(service: AssetService, manager: CurrentUser, member: CurrentUser) -> None:
    a = (await up(service, manager)).asset
    u = await service.update(manager, a.id, description="neu", visibility=Visibility.INTERNAL, asset_type="datasheet")
    assert u.description == "neu" and u.visibility == "internal" and u.asset_type_id is not None
    assert u.updated_by == "u1" and u.updated_at >= a.updated_at
    kept = await service.update(manager, a.id, visibility=Visibility.MEMBER)
    assert kept.description == "neu"
    cleared = await service.update(manager, a.id, description=None)
    assert cleared.description is None
    with pytest.raises(InvalidAssetRequest):
        await service.update(manager, a.id, asset_type="nope")
    await service.update(manager, a.id, visibility=Visibility.INTERNAL)
    with pytest.raises(AssetNotFound):
        await service.update(member, a.id, description="x")


async def test_replace_keeps_id_and_stores_previous(service: AssetService, manager: CurrentUser,
                                                    assets_cfg: AssetsConfig) -> None:
    a = (await up(service, manager)).asset
    old_uri, old_hash = a.uri, a.hash_
    r = await service.replace_file(manager, a.id, chunks([PDF2]), "v2.pdf")
    assert r.id == a.id and r.hash_ != old_hash and r.replaced_hash == old_hash
    assert r.replaced_uri == old_uri and r.replaced_filename == "a.pdf" and r.replaced_at is not None
    assert r.replaced_mime == "application/pdf" and r.replaced_size == len(PDF)
    assert r.original_filename == "v2.pdf" and r.size == len(PDF2)
    assert service.storage.path_for(old_uri).exists() and service.storage.path_for(r.uri).exists()


async def test_replace_same_hash_is_noop(service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig) -> None:
    a = (await up(service, manager)).asset
    r = await service.replace_file(manager, a.id, chunks([PDF]), "z.pdf")
    assert r.replaced_uri is None and r.original_filename == "a.pdf"
    assert service.storage.path_for(r.uri).exists()
    assert len(files_on_disk(assets_cfg)) == 1


async def test_replace_with_other_assets_content_conflicts(service: AssetService, manager: CurrentUser,
                                                           assets_cfg: AssetsConfig) -> None:
    a = (await up(service, manager)).asset
    b = (await up(service, manager, data=PDF2)).asset
    with pytest.raises(AssetConflict) as e:
        await service.replace_file(manager, a.id, chunks([PDF2]), None)
    assert e.value.existing_id == b.id
    assert len(files_on_disk(assets_cfg)) == 2


async def test_replace_twice_purges_older_file(service: AssetService, manager: CurrentUser) -> None:
    a = (await up(service, manager)).asset
    first_uri = a.uri
    r1 = await service.replace_file(manager, a.id, chunks([PDF2]), None)
    r2 = await service.replace_file(manager, a.id, chunks([PDF3]), None)
    assert not service.storage.path_for(first_uri).exists()
    assert service.storage.path_for(r1.uri).exists() and r2.replaced_uri == r1.uri


async def test_replace_rejects_bad_content_and_external(service: AssetService, manager: CurrentUser,
                                                        assets_cfg: AssetsConfig) -> None:
    a = (await up(service, manager)).asset
    with pytest.raises(UnsupportedMediaType):
        await service.replace_file(manager, a.id, chunks([b"MZ\x90\x00" + b"\x00" * 60]), None)
    ext = (await service.add_external(manager, "https://e.org/a", "gal", None, None, None)).asset
    with pytest.raises(InvalidAssetRequest):
        await service.replace_file(manager, ext.id, chunks([PDF2]), None)
    assert len(files_on_disk(assets_cfg)) == 1


async def test_restore_file_swaps_back(service: AssetService, manager: CurrentUser) -> None:
    a = (await up(service, manager)).asset
    r = await service.replace_file(manager, a.id, chunks([PDF2]), "v2.pdf")
    s = await service.restore_file(manager, a.id)
    assert s.hash_ == a.hash_ and s.uri == a.uri and s.original_filename == "a.pdf"
    assert s.replaced_hash == r.hash_ and s.replaced_uri == r.uri and s.replaced_filename == "v2.pdf"
    assert service.storage.path_for(a.uri).exists() and service.storage.path_for(r.uri).exists()
    back = await service.restore_file(manager, a.id)
    assert back.hash_ == r.hash_


async def test_restore_file_without_replaced_invalid(service: AssetService, manager: CurrentUser) -> None:
    a = (await up(service, manager)).asset
    with pytest.raises(InvalidAssetRequest):
        await service.restore_file(manager, a.id)


async def test_restore_file_conflicts_with_other_live_asset(service: AssetService, manager: CurrentUser) -> None:
    a = (await up(service, manager)).asset
    await service.replace_file(manager, a.id, chunks([PDF2]), None)
    await up(service, manager)  # another live asset now owns the old content
    with pytest.raises(AssetConflict):
        await service.restore_file(manager, a.id)


async def test_replace_resets_preview_and_schedules(service: AssetService, manager: CurrentUser,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    a = (await up(service, manager, data=PNG, name="a.png")).asset
    a.preview_status = PreviewStatus.READY
    a.preview_uri = "file://x/preview"
    await AssetRepo.save(a)
    calls: list[tuple[UUID, str]] = []
    monkeypatch.setattr(preview_hook, "schedule_preview", _record(calls))
    r = await service.replace_file(manager, a.id, chunks([PNG2]), "b.png")
    assert r.preview_status == PreviewStatus.PENDING and r.preview_uri is None
    assert calls == [(a.id, r.hash_)]
    await service.restore_file(manager, a.id)
    assert calls[-1] == (a.id, a.hash_) and len(calls) == 2


async def test_concurrent_identical_uploads_dedup(service: AssetService, manager: CurrentUser,
                                                  assets_cfg: AssetsConfig) -> None:
    import asyncio
    r = await asyncio.gather(up(service, manager), up(service, manager))
    assert sorted(x.created for x in r) == [False, True]
    assert r[0].asset.id == r[1].asset.id
    assert len(files_on_disk(assets_cfg)) == 1 and len(await AssetRepo.get_all()) == 1


async def test_upload_failure_after_write_discards_temp(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(_: str) -> None:
        raise RuntimeError("db down")
    monkeypatch.setattr(AssetRepo, "find_live_by_hash", boom)
    with pytest.raises(RuntimeError):
        await up(service, manager)
    assert files_on_disk(assets_cfg) == [] and await AssetRepo.get_all() == []

    def bad_commit(*a: object) -> None:
        raise OSError("disk")
    monkeypatch.undo()
    monkeypatch.setattr(service.storage, "commit", bad_commit)
    with pytest.raises(OSError):
        await up(service, manager)
    assert files_on_disk(assets_cfg) == [] and await AssetRepo.get_all() == []


async def test_replace_failure_after_write_discards_temp(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    a = (await up(service, manager)).asset

    async def boom(_: str) -> None:
        raise RuntimeError("db down")
    monkeypatch.setattr(AssetRepo, "find_live_by_hash", boom)
    with pytest.raises(RuntimeError):
        await service.replace_file(manager, a.id, chunks([PDF2]), None)
    assert len(files_on_disk(assets_cfg)) == 1


async def test_upload_with_item_id_links(service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    item = await make_item()
    r = await service.upload(manager, chunks([PDF]), "a.pdf", "gal", None, None, item.id)
    assert await AssetRepo.item_ids(r.asset.id) == [item.id]
    assert (await AssetRepo.get_by_id(r.asset.id)).released_at is None


async def test_upload_dedup_with_item_id_links(
        service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    a = await up(service, manager)
    item = await make_item()
    b = await service.upload(manager, chunks([PDF]), "a.pdf", "gal", None, None, item.id)
    assert not b.created and await AssetRepo.item_ids(a.asset.id) == [item.id]


async def test_upload_missing_item_leaves_nothing(service: AssetService, manager: CurrentUser,
                                                  assets_cfg: AssetsConfig) -> None:
    with pytest.raises(AssetNotFound):
        await service.upload(manager, chunks([PDF]), "a.pdf", "gal", None, None, uuid4())
    assert files_on_disk(assets_cfg) == [] and await AssetRepo.get_all() == []


async def test_external_with_item_id_links_and_missing_item(service: AssetService, manager: CurrentUser,
                                                            make_item: MakeItem) -> None:
    item = await make_item()
    r = await service.add_external(manager, "https://x.test/a", "gal", None, None, item.id)
    assert await AssetRepo.item_ids(r.asset.id) == [item.id]
    with pytest.raises(AssetNotFound):
        await service.add_external(manager, "https://x.test/b", "gal", None, None, uuid4())
    assert await AssetRepo.find_live_by_uri("https://x.test/b") is None


async def test_update_internal_on_map_asset_conflicts(service: AssetService, manager: CurrentUser) -> None:
    from depot_server.db2.repository.item.repo_storage_location import StorageLocationRepo
    a = await up(service, manager, visibility=Visibility.MEMBER)
    loc = await StorageLocationRepo.create(id=uuid4(), name="l", map_asset=a.asset)
    with pytest.raises(AssetConflict):
        await service.update(manager, a.asset.id, visibility=Visibility.INTERNAL)
    assert (await AssetRepo.get_by_id(a.asset.id)).visibility == "member"
    assert loc


async def test_replace_vanished_asset_not_found(service: AssetService, manager: CurrentUser,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    a = await up(service, manager)

    real = AssetRepo.get_live
    calls = []

    async def flaky(asset_id: UUID) -> Asset | None:
        calls.append(1)
        return await real(asset_id) if len(calls) == 1 else None
    monkeypatch.setattr(AssetRepo, "get_live", flaky)
    with pytest.raises(AssetNotFound):
        await service.replace_file(manager, a.asset.id, chunks([PDF2]), "b.pdf")


async def test_external_malformed_url_rejected(service: AssetService, manager: CurrentUser) -> None:
    for url in ("http://[x", "http://x.test/a\0b"):
        with pytest.raises(InvalidAssetRequest):
            await service.add_external(manager, url, "gal", None, None, None)


async def test_nul_in_description_rejected(
        service: AssetService, manager: CurrentUser, assets_cfg: AssetsConfig) -> None:
    with pytest.raises(InvalidAssetRequest):
        await service.upload(manager, chunks([PDF]), "a.pdf", "gal", None, "a\0b", None)
    with pytest.raises(InvalidAssetRequest):
        await service.add_external(manager, "https://x.test/a", "gal", None, "a\0b", None)
    assert await AssetRepo.get_all() == [] and files_on_disk(assets_cfg) == []
    a = (await up(service, manager)).asset
    with pytest.raises(InvalidAssetRequest):
        await service.update(manager, a.id, description="a\0b")
    assert (await AssetRepo.get_by_id(a.id)).description is None


async def test_nul_in_filename_stripped(service: AssetService, manager: CurrentUser) -> None:
    a = (await up(service, manager, name="a\0b.pdf")).asset
    assert a.original_filename == "ab.pdf"
    r = await service.replace_file(manager, a.id, chunks([PDF2]), "\0c.pdf")
    assert r.original_filename == "c.pdf"
