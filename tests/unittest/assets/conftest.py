from uuid import uuid4

import pytest
import pytest_asyncio

from depot_server.auth import CurrentUser
from depot_server.auth.permissions import resolve_permissions
from depot_server.config import config
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Item, ItemGroup
from depot_server.db2.models.common import Condition
from depot_server.db2.models.item.item_group import PsaCategory
from depot_server.logic.assets.catalog import seed_asset_catalog
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage


@pytest.fixture
def assets_cfg(tmp_path) -> AssetsConfig:
    """Packaged asset catalog (from config.yaml) with storage under tmp_path."""
    return config.assets.model_copy(update={"storage_path": str(tmp_path)})


@pytest_asyncio.fixture
async def seeded(tortoise_db, assets_cfg):
    await seed_asset_catalog(assets_cfg)
    return assets_cfg


@pytest_asyncio.fixture
async def make_item(tortoise_db):
    """Factory: creates an ItemGroup and an Item in it; keyword overrides apply to the Item."""
    async def _make_item(**overrides) -> Item:
        group = await ItemGroup.create(id=uuid4(), name="group", description="d",
                                       psa_category=PsaCategory.NONE)
        values = {
            "id": uuid4(),
            "group": group,
            "external_id": f"ext-{uuid4()}",
            "created_by": uuid4(),
            "name": "item",
            "lendable": True,
            "condition": Condition.GOOD,
        }
        values.update(overrides)
        return await Item.create(**values)

    return _make_item


@pytest.fixture
def manager():
    return CurrentUser(id="u1", permissions=resolve_permissions(["manager"]))


@pytest.fixture
def member():
    return CurrentUser(id="u2", permissions=resolve_permissions([]))


@pytest_asyncio.fixture
async def service(seeded, assets_cfg):
    return AssetService(LocalStorage(assets_cfg.storage_path), assets_cfg)
