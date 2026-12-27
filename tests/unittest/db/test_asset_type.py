from uuid import uuid4

import pytest

from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo

pytestmark = pytest.mark.asyncio


async def test_get_by_name_returns_matching_type(tortoise_db: None) -> None:
    gal = await AssetTypeRepo.create(id=uuid4(), name="gal", description="Gallery",
                                     default_visibility=Visibility.MEMBER)
    await AssetTypeRepo.create(id=uuid4(), name="manual", description="Manual", default_visibility=Visibility.INTERNAL)

    found = await AssetTypeRepo.get_by_name("gal")

    assert found is not None and found.id == gal.id
    assert found.default_visibility == Visibility.MEMBER


async def test_get_by_name_unknown_is_none(tortoise_db: None) -> None:
    await AssetTypeRepo.create(id=uuid4(), name="gal", description="Gallery")

    assert await AssetTypeRepo.get_by_name("nope") is None
    assert await AssetTypeRepo.get_by_name("GAL") is None  # names are case sensitive


async def test_default_visibility_defaults_to_member(tortoise_db: None) -> None:
    created = await AssetTypeRepo.create(id=uuid4(), name="gal", description="Gallery")

    fetched = await AssetTypeRepo.get_by_name("gal")

    assert fetched is not None and fetched.default_visibility == Visibility.MEMBER
    assert created.name == "gal"
