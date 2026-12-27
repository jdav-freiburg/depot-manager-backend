import logging
from uuid import uuid4

import pytest

from depot_server.config.config import AssetsConfig
from depot_server.db2.models import AssetType
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo
from depot_server.logic.assets.catalog import seed_asset_catalog


@pytest.mark.asyncio
async def test_seed_creates_types_and_mimes(tortoise_db: None, assets_cfg: AssetsConfig) -> None:
    await seed_asset_catalog(assets_cfg)
    gal = await AssetTypeRepo.get_by_name("gal")
    assert gal.default_visibility == Visibility.MEMBER
    assert (await AssetTypeRepo.get_by_name("service_certificate")).default_visibility == Visibility.INTERNAL
    assert (await MimeTypeRepo.get_by_mime("image/png")).preview is True


@pytest.mark.asyncio
async def test_seed_updates_existing(tortoise_db: None, assets_cfg: AssetsConfig) -> None:
    await seed_asset_catalog(assets_cfg)
    changed = assets_cfg.model_copy(deep=True)
    changed.types[1].description = "neue Beschreibung"
    changed.types[1].default_visibility = "internal"
    changed.mime_types[0].preview = False
    await seed_asset_catalog(changed)

    assert await AssetType.filter(name="gal").count() == 1
    gal = await AssetTypeRepo.get_by_name("gal")
    assert gal.description == "neue Beschreibung"
    assert gal.default_visibility == Visibility.INTERNAL
    assert (await MimeTypeRepo.get_by_mime("image/jpeg")).preview is False


@pytest.mark.asyncio
async def test_seed_keeps_entries_missing_from_config(tortoise_db: None, assets_cfg: AssetsConfig,
                                                      caplog: pytest.LogCaptureFixture) -> None:
    await seed_asset_catalog(assets_cfg)
    await AssetTypeRepo.create(id=uuid4(), name="legacy", description="old", default_visibility=Visibility.MEMBER)

    with caplog.at_level(logging.WARNING):
        await seed_asset_catalog(assets_cfg)

    assert await AssetTypeRepo.get_by_name("legacy") is not None
    assert any("legacy" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
