"""logic/assets/use_cases.py: the API-facing asset use cases, against the test database and tmp storage.

These cover the business behaviour the HTTP tests (`tests/unittest/api2/test_asset.py`) only mock: dedup, visibility,
paging, partial updates, restore.
"""
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from depot_server.api2.models.asset import (
    AssetInfo, AssetList, AssetPatch, ExternalAssetCreate, PreviewStatus, Visibility,
)
from depot_server.auth import CurrentUser
from depot_server.logic.assets import lifecycle, use_cases
from depot_server.logic.assets.errors import AssetConflict, AssetNotFound, InvalidAssetRequest
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.use_cases import AssetResult

from .conftest import MakeItem

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PDF2 = b"%PDF-1.4\nother\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 20


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def _up(service: AssetService, user: CurrentUser, data: bytes = PDF, name: str = "a.pdf",
              asset_type: str = "gal", visibility: Visibility | None = None, description: str | None = None,
              item_id: UUID | None = None) -> AssetResult:
    return await use_cases.upload_asset(service, user, _chunks(data), name, asset_type, visibility, description,
                                        item_id)


async def _list(user: CurrentUser, asset_type: str | None = None, visibility: Visibility | None = None,
                item_id: UUID | None = None, search: str | None = None, deleted: bool = False, limit: int = 50,
                offset: int = 0) -> AssetList:
    return await use_cases.list_assets(user, asset_type, visibility, item_id, search, deleted, limit, offset)


# ---- upload / external ----

async def test_upload_returns_info_and_created_flag(service: AssetService, manager: CurrentUser) -> None:
    first = await _up(service, manager)

    assert first.created is True
    info = first.info
    assert isinstance(info, AssetInfo)
    assert info.mimetype == "application/pdf" and info.size == len(PDF) and info.sha256 is not None
    assert info.asset_type == "gal" and info.visibility == Visibility.MEMBER
    assert info.reference_count == 0 and info.has_replaced_file is False
    assert info.original_filename == "a.pdf" and info.external_url is None and info.deleted_at is None
    assert info.preview_status == PreviewStatus.NONE
    assert info.created_by == "u1" == info.updated_by


async def test_upload_duplicate_returns_existing_with_created_false(
        service: AssetService, manager: CurrentUser) -> None:
    first = await _up(service, manager)
    second = await _up(service, manager, name="other.pdf")

    assert second.created is False and second.info.id == first.info.id


async def test_upload_internal_over_member_duplicate_conflicts_with_existing_id(
        service: AssetService, manager: CurrentUser) -> None:
    first = await _up(service, manager)

    with pytest.raises(AssetConflict) as e:
        await _up(service, manager, visibility=Visibility.INTERNAL)

    assert e.value.existing_id == first.info.id


async def test_upload_uses_api_visibility_and_item_and_description(
        service: AssetService, manager: CurrentUser, make_item: MakeItem) -> None:
    item = await make_item()

    result = await _up(service, manager, visibility=Visibility.INTERNAL, description="desc", item_id=item.id)

    assert result.info.visibility == Visibility.INTERNAL and result.info.description == "desc"
    assert result.info.reference_count == 1


async def test_upload_previewable_is_pending(service: AssetService, manager: CurrentUser) -> None:
    result = await _up(service, manager, PNG, "b.png")

    assert result.info.preview_status == PreviewStatus.PENDING


async def test_upload_survives_broker_down(service: AssetService, manager: CurrentUser,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    from depot_server.worker import app

    def broker_down(*args: object, **kwargs: object) -> None:
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(app, "send_task", broker_down)

    result = await _up(service, manager, PNG, "b.png")

    assert result.created is True
    assert result.info.preview_status == PreviewStatus.PENDING


async def test_add_external_returns_url_and_dedups(service: AssetService, manager: CurrentUser) -> None:
    payload = ExternalAssetCreate(url="https://example.org/x", asset_type="gal")

    first = await use_cases.add_external_asset(service, manager, payload)
    again = await use_cases.add_external_asset(service, manager, payload)

    assert first.created is True and again.created is False and again.info.id == first.info.id
    assert first.info.external_url == "https://example.org/x"
    assert first.info.sha256 is None and first.info.mimetype is None


@pytest.mark.parametrize("url", ["ftp://x/y", "http://[x"])
async def test_add_external_rejects_bad_url(service: AssetService, manager: CurrentUser, url: str) -> None:
    with pytest.raises(InvalidAssetRequest):
        await use_cases.add_external_asset(service, manager, ExternalAssetCreate(url=url, asset_type="gal"))


# ---- info / delivery ----

async def test_get_asset_info_counts_references(service: AssetService, manager: CurrentUser,
                                                make_item: MakeItem) -> None:
    asset_id = (await _up(service, manager)).info.id
    item, other = await make_item(), await make_item()
    await lifecycle.link_item(manager, asset_id, item.id)
    await lifecycle.link_item(manager, asset_id, other.id)

    assert (await use_cases.get_asset_info(service, manager, asset_id)).reference_count == 2

    await lifecycle.unlink_item(manager, asset_id, item.id)
    assert (await use_cases.get_asset_info(service, manager, asset_id)).reference_count == 1


async def test_get_asset_delivery_returns_dto_for_file(service: AssetService, manager: CurrentUser) -> None:
    info = (await _up(service, manager, name="doc.pdf")).info

    delivery = await use_cases.get_asset_delivery(service, manager, info.id)

    assert delivery.id == info.id and delivery.uri == f"file://{info.id}/{info.sha256}"
    assert delivery.mime_id == "application/pdf" and delivery.hash_ == info.sha256
    assert delivery.original_filename == "doc.pdf"
    assert delivery.preview_uri is None and delivery.preview_status == PreviewStatus.NONE


async def test_get_asset_delivery_external_has_url_and_no_hash(service: AssetService, manager: CurrentUser) -> None:
    created = await use_cases.add_external_asset(
        service, manager, ExternalAssetCreate(url="https://example.org/x", asset_type="gal"))

    delivery = await use_cases.get_asset_delivery(service, manager, created.info.id)

    assert delivery.uri == "https://example.org/x" and delivery.hash_ is None and delivery.mime_id is None


async def test_unknown_and_binned_assets_are_not_found(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager)).info.id
    await lifecycle.delete(manager, asset_id, force=False)

    for missing in (uuid4(), asset_id):
        with pytest.raises(AssetNotFound):
            await use_cases.get_asset_info(service, manager, missing)
        with pytest.raises(AssetNotFound):
            await use_cases.get_asset_delivery(service, manager, missing)


async def test_member_never_sees_internal_asset(service: AssetService, manager: CurrentUser, member: CurrentUser,
                                                make_item: MakeItem) -> None:
    item = await make_item()
    internal = (await _up(service, manager, visibility=Visibility.INTERNAL, item_id=item.id)).info
    assert internal.reference_count == 1
    public = (await _up(service, manager, PDF2, item_id=item.id)).info

    with pytest.raises(AssetNotFound):
        await use_cases.get_asset_info(service, member, internal.id)
    with pytest.raises(AssetNotFound):
        await use_cases.get_asset_delivery(service, member, internal.id)  # also serves the preview route
    assert (await use_cases.get_asset_info(service, manager, internal.id)).id == internal.id

    listing = await _list(member)
    assert [i.id for i in listing.items] == [public.id] and listing.total == 1
    by_item = await _list(member, item_id=item.id)
    assert [i.id for i in by_item.items] == [public.id] and by_item.total == 1
    forced = await _list(member, visibility=Visibility.INTERNAL)
    assert forced.items == [] and forced.total == 0
    assert (await _list(manager)).total == 2


# ---- listing ----

async def test_list_filters_and_paging(service: AssetService, manager: CurrentUser) -> None:
    await _up(service, manager, description="alpha")
    await _up(service, manager, PNG, "b.png", description="beta")

    found = await _list(manager, search="alpha")
    assert found.total == 1 and found.limit == 50 and found.offset == 0
    assert found.items[0].description == "alpha"
    assert (await _list(manager, search="b.png")).total == 1  # matches the filename too
    page = await _list(manager, limit=1, offset=1)
    assert len(page.items) == 1 and page.total == 2 and (page.limit, page.offset) == (1, 1)
    assert (await _list(manager, limit=1, offset=2)).items == []


async def test_list_filters_by_type_and_visibility(service: AssetService, manager: CurrentUser) -> None:
    gal = (await _up(service, manager)).info
    internal = (await _up(service, manager, PDF2, asset_type="map", visibility=Visibility.INTERNAL)).info

    assert [i.id for i in (await _list(manager, asset_type="gal")).items] == [gal.id]
    assert [i.id for i in (await _list(manager, visibility=Visibility.INTERNAL)).items] == [internal.id]
    assert [i.id for i in (await _list(manager, visibility=Visibility.MEMBER)).items] == [gal.id]


async def test_list_deleted_shows_only_binned_assets(service: AssetService, manager: CurrentUser) -> None:
    kept = (await _up(service, manager)).info
    gone = (await _up(service, manager, PDF2)).info
    await lifecycle.delete(manager, gone.id, force=False)

    live = await _list(manager)
    binned = await _list(manager, deleted=True)

    assert [i.id for i in live.items] == [kept.id]
    assert [i.id for i in binned.items] == [gone.id] and binned.items[0].deleted_at is not None


# ---- update ----

async def test_update_changes_given_fields(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager)).info.id

    info = await use_cases.update_asset(
        service, manager, asset_id, AssetPatch(description="new", visibility=Visibility.INTERNAL))

    assert info.description == "new" and info.visibility == Visibility.INTERNAL


async def test_update_description_null_clears_only_when_given(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager, description="keep me")).info.id

    untouched = await use_cases.update_asset(service, manager, asset_id, AssetPatch(visibility=Visibility.INTERNAL))
    assert untouched.description == "keep me" and untouched.visibility == Visibility.INTERNAL

    cleared = await use_cases.update_asset(service, manager, asset_id, AssetPatch.model_validate({"description": None}))
    assert cleared.description is None and cleared.visibility == Visibility.INTERNAL  # visibility untouched


async def test_update_asset_type_and_unknown_type(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager)).info.id

    assert (await use_cases.update_asset(service, manager, asset_id, AssetPatch(asset_type="map"))).asset_type == "map"
    with pytest.raises(InvalidAssetRequest):
        await use_cases.update_asset(service, manager, asset_id, AssetPatch(asset_type="nope"))


async def test_update_hidden_asset_is_not_found_for_member(service: AssetService, manager: CurrentUser,
                                                           member: CurrentUser) -> None:
    asset_id = (await _up(service, manager, visibility=Visibility.INTERNAL)).info.id

    with pytest.raises(AssetNotFound):
        await use_cases.update_asset(service, member, asset_id, AssetPatch(description="x"))


# ---- replace / restore ----

async def test_replace_and_restore_file(service: AssetService, manager: CurrentUser) -> None:
    original = (await _up(service, manager)).info

    replaced = await use_cases.replace_asset_file(service, manager, original.id, _chunks(PDF2), "b.pdf")
    assert replaced.has_replaced_file is True and replaced.sha256 != original.sha256
    assert replaced.original_filename == "b.pdf"

    restored = await use_cases.restore_asset_file(service, manager, original.id)
    assert restored.sha256 == original.sha256
    assert (await use_cases.restore_asset_file(service, manager, original.id)).sha256 == replaced.sha256  # swaps


async def test_restore_file_without_replaced_is_invalid(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager)).info.id

    with pytest.raises(InvalidAssetRequest):
        await use_cases.restore_asset_file(service, manager, asset_id)


async def test_replace_keeps_files_in_storage(service: AssetService, manager: CurrentUser,
                                              tmp_path: Path) -> None:
    original = (await _up(service, manager)).info

    await use_cases.replace_asset_file(service, manager, original.id, _chunks(PDF2), None)

    assert len([p for p in (tmp_path / str(original.id)).iterdir()]) == 2  # current and replaced file


async def test_restore_asset_takes_it_out_of_the_bin(service: AssetService, manager: CurrentUser) -> None:
    asset_id = (await _up(service, manager)).info.id
    await lifecycle.delete(manager, asset_id, force=False)

    restored = await use_cases.restore_asset(manager, asset_id)

    assert restored.id == asset_id and restored.deleted_at is None
    assert (await use_cases.get_asset_info(service, manager, asset_id)).deleted_at is None
    with pytest.raises(InvalidAssetRequest):  # not in the bin anymore
        await use_cases.restore_asset(manager, asset_id)


async def test_restore_unknown_asset_is_not_found(service: AssetService, manager: CurrentUser) -> None:
    with pytest.raises(AssetNotFound):
        await use_cases.restore_asset(manager, uuid4())
