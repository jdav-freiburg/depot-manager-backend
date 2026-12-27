from collections.abc import AsyncIterator
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from depot_server.api2.models.asset import PreviewStatus as ApiPreviewStatus, Visibility as ApiVisibility
from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset
from depot_server.db2.models.asset import enums as db_enums
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.convert import (
    AssetDelivery, asset_from_orm, delivery_from_orm, to_api_visibility, to_db_visibility,
)
from depot_server.logic.assets.service import AssetService

from .conftest import MakeItem

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 20


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


@pytest.mark.parametrize("db_value,api_value", [(db_enums.Visibility.MEMBER, ApiVisibility.MEMBER),
                                                (db_enums.Visibility.INTERNAL, ApiVisibility.INTERNAL)])
async def test_visibility_conversion_roundtrips_by_value(db_value: db_enums.Visibility,
                                                         api_value: ApiVisibility) -> None:
    assert to_api_visibility(db_value) is api_value
    assert to_db_visibility(api_value) is db_value
    assert to_db_visibility(to_api_visibility(db_value)) is db_value


@pytest.mark.parametrize("converter", [to_api_visibility, to_db_visibility])
async def test_visibility_conversion_rejects_unknown_value(converter: object) -> None:
    with pytest.raises(ValueError):
        converter("secret")  # type: ignore[operator]  # parametrised callable


async def _upload(service: AssetService, user: CurrentUser, data: bytes = PDF, name: str = "doc.pdf") -> Asset:
    asset = (await service.upload(user, _chunks(data), name, "gal", None, "desc", None)).asset
    return asset


async def test_asset_from_orm_maps_all_fields(service: AssetService, manager: CurrentUser,
                                              make_item: MakeItem) -> None:
    asset = await _upload(service, manager)
    await lifecycle.link_item(manager, asset.id, (await make_item()).id)
    asset = await AssetRepo.get_live(asset.id) or asset

    info = await asset_from_orm(asset)

    assert info.id == asset.id and info.asset_type == "gal" and info.visibility == ApiVisibility.MEMBER
    assert info.mimetype == "application/pdf" and info.sha256 == asset.hash_ and info.size == len(PDF)
    assert info.original_filename == "doc.pdf" and info.description == "desc"
    assert info.external_url is None and info.preview_status == ApiPreviewStatus.NONE
    assert info.reference_count == 1 and info.has_replaced_file is False and info.deleted_at is None
    assert (info.created_by, info.updated_by) == ("u1", "u1")
    assert info.created_at == asset.created_at and info.updated_at == asset.updated_at


async def test_asset_from_orm_external_exposes_url_instead_of_hash(seeded: AssetsConfig) -> None:
    from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo

    asset_type = await AssetTypeRepo.get_by_name("gal")
    assert asset_type is not None
    now = datetime.now(timezone.utc)
    asset = await AssetRepo.create(
        id=uuid4(), asset_type=asset_type, created_by="u", created_at=now, updated_by="u", updated_at=now,
        uri="https://example.org/x")

    info = await asset_from_orm(asset)

    assert info.external_url == "https://example.org/x"
    assert info.sha256 is None and info.mimetype is None and info.size is None


async def test_asset_from_orm_reports_replaced_file_deleted_and_preview(
        service: AssetService, manager: CurrentUser) -> None:
    asset = await _upload(service, manager, PNG, "b.png")
    await service.replace_file(manager, asset.id, _chunks(PNG + b"x"), "c.png")
    await lifecycle.delete(manager, asset.id, force=False)
    fresh = await AssetRepo.get_any(asset.id)
    assert fresh is not None

    info = await asset_from_orm(fresh)

    assert info.has_replaced_file is True and info.deleted_at is not None
    assert info.preview_status == ApiPreviewStatus.PENDING


async def test_delivery_from_orm_copies_what_the_http_layer_needs(service: AssetService,
                                                                  manager: CurrentUser) -> None:
    asset = await _upload(service, manager)

    delivery = delivery_from_orm(asset)

    assert delivery == AssetDelivery(
        id=asset.id, uri=f"file://{asset.id}/{asset.hash_}", mime_id="application/pdf", hash_=asset.hash_,
        original_filename="doc.pdf", preview_uri=None, preview_status=ApiPreviewStatus.NONE)


async def test_delivery_from_orm_exposes_ready_preview(service: AssetService, manager: CurrentUser) -> None:
    asset = await _upload(service, manager, PNG, "b.png")
    assert asset.hash_ is not None
    uri = f"file://{asset.id}/preview-{asset.hash_}.webp"
    assert await AssetRepo.set_preview_if_hash(asset.id, asset.hash_, db_enums.PreviewStatus.READY, uri)
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh is not None

    delivery = delivery_from_orm(fresh)

    assert delivery.preview_status == ApiPreviewStatus.READY and delivery.preview_uri == uri
