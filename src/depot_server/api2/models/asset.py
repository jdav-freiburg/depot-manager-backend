from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel


class Visibility(StrEnum):
    MEMBER = "member"
    INTERNAL = "internal"


class PreviewStatus(StrEnum):
    NONE = "none"
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class AssetInfo(BaseModel):
    id: UUID
    asset_type: str
    visibility: Visibility
    mimetype: str | None = None
    sha256: str | None = None
    size: int | None = None
    original_filename: str | None = None
    description: str | None = None
    external_url: str | None = None
    preview_status: PreviewStatus
    reference_count: int
    has_replaced_file: bool
    deleted_at: datetime | None = None
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str


class AssetList(BaseModel):
    items: list[AssetInfo]
    total: int
    limit: int
    offset: int


class AssetPatch(BaseModel):
    """Only fields present in the request body are changed; `description: null` clears it."""
    description: str | None = None
    visibility: Visibility | None = None
    asset_type: str | None = None


class ExternalAssetCreate(BaseModel):
    url: str
    asset_type: str
    visibility: Visibility | None = None
    description: str | None = None
    item_id: UUID | None = None
