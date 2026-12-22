from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel

from depot_server.db2.models.asset.enums import PreviewStatus, Visibility


class AssetInfo(BaseModel):
    id: UUID
    asset_type: str
    visibility: Visibility
    mimetype: Optional[str] = None
    sha256: Optional[str] = None
    size: Optional[int] = None
    original_filename: Optional[str] = None
    description: Optional[str] = None
    external_url: Optional[str] = None
    preview_status: PreviewStatus
    reference_count: int
    has_replaced_file: bool
    deleted_at: Optional[datetime] = None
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
    description: Optional[str] = None
    visibility: Optional[Visibility] = None
    asset_type: Optional[str] = None


class ExternalAssetCreate(BaseModel):
    url: str
    asset_type: str
    visibility: Optional[Visibility] = None
    description: Optional[str] = None
    item_id: Optional[UUID] = None
