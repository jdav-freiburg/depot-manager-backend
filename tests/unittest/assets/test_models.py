from datetime import datetime, timezone
from uuid import uuid4

import pytest

from depot_server.db2.models import Asset, AssetType
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility


@pytest.mark.asyncio
async def test_external_asset_needs_no_hash_or_mime(tortoise_db: None) -> None:
    t = await AssetType.create(id=uuid4(), name="t", description="d")
    now = datetime.now(timezone.utc)
    a = await Asset.create(id=uuid4(), asset_type=t, created_by="u1", created_at=now,
                           updated_by="u1", updated_at=now, uri="https://example.org/x.pdf",
                           hash_=None, mime=None)
    assert (await Asset.get(id=a.id)).hash_ is None


@pytest.mark.asyncio
async def test_asset_defaults(tortoise_db: None) -> None:
    t = await AssetType.create(id=uuid4(), name="t", description="d")
    now = datetime.now(timezone.utc)
    a = await Asset.create(id=uuid4(), asset_type=t, created_by="u1", created_at=now,
                           updated_by="u1", updated_at=now, uri="https://example.org/x.pdf")
    a = await Asset.get(id=a.id)
    assert a.visibility == Visibility.MEMBER
    assert a.preview_status == PreviewStatus.NONE
    assert a.deleted_at is None
    assert t.default_visibility == Visibility.MEMBER
