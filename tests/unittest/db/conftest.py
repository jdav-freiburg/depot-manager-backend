from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import pytest_asyncio

from depot_server.db2.models import Asset, AssetType, Item, ItemGroup
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.models.common import Condition
from depot_server.db2.models.item.item_group import PsaCategory

# Factory fixtures: keyword overrides apply to the created row
MakeAsset = Callable[..., Awaitable[Asset]]
MakeItem = Callable[..., Awaitable[Item]]


@pytest_asyncio.fixture
async def make_asset(tortoise_db: None) -> MakeAsset:
    """Creates a live, member-visible file asset without any catalog seed; `asset_type=` takes an AssetType name."""
    now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    async def _make_asset(**overrides: Any) -> Asset:
        type_name = overrides.pop("asset_type", "gal")
        asset_type, _ = await AssetType.get_or_create(
            name=type_name, defaults={"id": uuid4(), "description": type_name, "default_visibility": Visibility.MEMBER})
        values: dict[str, Any] = {
            "id": uuid4(), "asset_type": asset_type, "created_by": "u1", "created_at": now, "updated_by": "u1",
            "updated_at": now, "uri": "file://x/y", "hash_": uuid4().hex,
        }
        values.update(overrides)
        return await Asset.create(**values)

    return _make_asset


@pytest_asyncio.fixture
async def make_item(tortoise_db: None) -> MakeItem:
    """Creates an Item in a fresh ItemGroup."""
    async def _make_item(**overrides: Any) -> Item:
        group = await ItemGroup.create(id=uuid4(), name="group", description="d", psa_category=PsaCategory.NONE)
        values: dict[str, Any] = {
            "id": uuid4(), "group": group, "external_id": f"ext-{uuid4()}", "created_by": uuid4(), "name": "item",
            "lendable": True, "condition": Condition.GOOD,
        }
        values.update(overrides)
        return await Item.create(**values)

    return _make_item
