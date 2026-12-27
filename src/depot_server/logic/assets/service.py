import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timezone
from types import EllipsisType
from typing import Any
from urllib.parse import urlparse
from uuid import UUID, uuid4

from depot_server.api2.models.asset import Visibility as ApiVisibility
from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.asset_type import AssetType
from depot_server.db2.models.asset.enums import PreviewStatus, Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.asset.repo_asset_type import AssetTypeRepo
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo
from depot_server.db2.repository.item.item import ItemRepo
from depot_server.logic.assets import lifecycle, preview_hook
from depot_server.logic.assets.access import can_read
from depot_server.logic.assets.errors import (
    AssetConflict, AssetNotFound, InvalidAssetRequest, UnsupportedMediaType,
)
from depot_server.logic.assets.locking import dedup_lock as _dedup_lock
from depot_server.logic.assets.sniff import detect_mime
from depot_server.logic.assets.storage import LocalStorage, TempFile


@dataclass
class UploadResult:
    asset: Asset
    created: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _check_text(value: str | None, name: str) -> None:
    """PostgreSQL text columns cannot store NUL characters."""
    if value is not None and "\0" in value:
        raise InvalidAssetRequest(f"{name} must not contain NUL characters")


def _clean_filename(filename: str | None) -> str | None:
    """A filename is informational only: drop NUL characters instead of rejecting the upload."""
    return filename.replace("\0", "") if filename is not None else None


class AssetService:
    def __init__(self, storage: LocalStorage, cfg: AssetsConfig) -> None:
        self.storage = storage
        self.cfg = cfg

    @property
    def dedup_lock(self) -> asyncio.Lock:
        """Serialises "look up live hash/uri, then insert/save"; one lock per running loop."""
        return _dedup_lock()

    # ---- helpers -------------------------------------------------------

    async def _asset_type(self, name: str) -> AssetType:
        asset_type = await AssetTypeRepo.get_by_name(name)
        if asset_type is None:
            raise InvalidAssetRequest(f"unknown asset type: {name}")
        return asset_type

    async def _validated_temp(self, chunks: AsyncIterator[bytes]) -> tuple[TempFile, str]:
        """Stream to a temp file and verify the real content type. Discards the temp on failure."""
        temp = await self.storage.write_temp(chunks, self.cfg.max_upload_mb * 1024 * 1024)
        try:
            mime = detect_mime(temp.path)
            if mime is None or await MimeTypeRepo.get_by_mime(mime) is None:
                raise UnsupportedMediaType(f"unsupported content type: {mime}")
        except BaseException:
            self.storage.discard(temp)
            raise
        return temp, mime

    @staticmethod
    async def _require_item(item_id: UUID | None) -> None:
        """Validate the target item before anything is created, so a bad item leaves no orphan."""
        if item_id is not None and await ItemRepo.get_by_id(item_id) is None:
            raise AssetNotFound(f"item {item_id}")

    @staticmethod
    async def _link(user: CurrentUser, result: UploadResult, item_id: UUID | None) -> UploadResult:
        """Caller holds the dedup lock (hence the `_locked` lifecycle variants)."""
        if item_id is None:
            return result
        try:
            await lifecycle.link_item_locked(user, result.asset.id, item_id)
        except BaseException:
            if result.created:  # e.g. item deleted meanwhile: do not leave an orphan behind
                await lifecycle.release_if_unreferenced_locked(result.asset)
            raise
        return result

    @staticmethod
    def _dedup_result(user: CurrentUser, existing: Asset, requested: Visibility) -> UploadResult:
        """Resolve a dedup hit per spec; never returns an asset the caller cannot read."""
        if not can_read(user, existing):
            # Behave like a plain conflict without naming the asset, so existence is not revealed.
            raise AssetConflict(None, "upload rejected")
        if requested == Visibility.INTERNAL and existing.visibility == Visibility.MEMBER:
            raise AssetConflict(
                existing.id,
                f"identical asset {existing.id} already exists with visibility member",
            )
        return UploadResult(asset=existing, created=False)

    # ---- reads ---------------------------------------------------------

    async def get_readable(self, user: CurrentUser, asset_id: UUID) -> Asset:
        asset = await AssetRepo.get_live(asset_id)
        if asset is None or not can_read(user, asset):
            raise AssetNotFound(str(asset_id))
        return asset

    # ---- create --------------------------------------------------------

    async def upload(self, user: CurrentUser, chunks: AsyncIterator[bytes], filename: str | None,
                     asset_type: str, visibility: Visibility | ApiVisibility | None,
                     description: str | None, item_id: UUID | None) -> UploadResult:
        _check_text(description, "description")
        visibility = Visibility(visibility) if visibility is not None else None
        filename = _clean_filename(filename)
        atype = await self._asset_type(asset_type)
        requested = visibility or Visibility(atype.default_visibility)
        await self._require_item(item_id)
        temp, mime = await self._validated_temp(chunks)
        try:
            async with self.dedup_lock:
                existing = await AssetRepo.find_live_by_hash(temp.sha256)
                if existing is not None:
                    self.storage.discard(temp)
                    result = self._dedup_result(user, existing, requested)
                    return await self._link(user, result, item_id)

                asset_id = uuid4()
                uri = self.storage.commit(temp, asset_id)
                now = _now()
                try:
                    asset = await AssetRepo.create(
                        id=asset_id, mime_id=mime, asset_type=atype, visibility=requested,
                        created_by=user.id, created_at=now, updated_by=user.id, updated_at=now,
                        uri=uri, description=description, original_filename=filename, size=temp.size,
                        hash_=temp.sha256, released_at=now,
                        preview_status=await preview_hook.initial_preview_status(mime),
                    )
                except BaseException:
                    self.storage.delete(uri)
                    raise
                result = await self._link(user, UploadResult(asset=asset, created=True), item_id)
        except BaseException:
            self.storage.discard(temp)  # no-op once committed
            raise
        if asset.preview_status == PreviewStatus.PENDING:
            await preview_hook.schedule_preview(asset.id, temp.sha256)
        return result

    async def add_external(self, user: CurrentUser, url: str, asset_type: str,
                           visibility: Visibility | ApiVisibility | None, description: str | None,
                           item_id: UUID | None) -> UploadResult:
        _check_text(description, "description")
        visibility = Visibility(visibility) if visibility is not None else None
        try:
            _check_text(url, "url")
            parsed = urlparse(url)
        except ValueError as e:  # e.g. "http://[x" (invalid IPv6 literal)
            raise InvalidAssetRequest(f"malformed url: {e}") from e
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise InvalidAssetRequest("url must be an absolute http(s) URL")
        atype = await self._asset_type(asset_type)
        requested = visibility or Visibility(atype.default_visibility)
        await self._require_item(item_id)

        async with self.dedup_lock:
            existing = await AssetRepo.find_live_by_uri(url)
            if existing is not None:
                return await self._link(user, self._dedup_result(user, existing, requested), item_id)

            now = _now()
            asset = await AssetRepo.create(
                id=uuid4(), mime_id=None, asset_type=atype, visibility=requested,
                created_by=user.id, created_at=now, updated_by=user.id, updated_at=now,
                uri=url, description=description, original_filename=None, size=None,
                hash_=None, released_at=now, preview_status=PreviewStatus.NONE,
            )
            return await self._link(user, UploadResult(asset=asset, created=True), item_id)

    # ---- update --------------------------------------------------------

    async def update(self, user: CurrentUser, asset_id: UUID, description: str | None | EllipsisType = ...,
                     visibility: Visibility | ApiVisibility | None = None, asset_type: str | None = None) -> Asset:
        """`description=...` (default) leaves it unchanged; None clears it. Writes only the changed columns."""
        visibility = Visibility(visibility) if visibility is not None else None
        await self.get_readable(user, asset_id)
        values: dict[str, Any] = {}  # Any: column values passed through to the ORM update
        if asset_type is not None:
            values["asset_type_id"] = (await self._asset_type(asset_type)).id
        if description is not ...:
            _check_text(description, "description")
            values["description"] = description
        if visibility is not None:
            values["visibility"] = visibility
        async with self.dedup_lock:  # map check and write must not interleave with set_location_map
            asset = await self.get_readable(user, asset_id)
            if visibility == Visibility.INTERNAL and await AssetRepo.location_ids(asset.id):
                raise AssetConflict(None, "asset is used as a storage location map and must stay member")
            if not await AssetRepo.update_live(asset, updated_by=user.id, updated_at=_now(), **values):
                raise AssetNotFound(str(asset_id))
        return asset

    # ---- file replace --------------------------------------------------

    def _delete_unless_current(self, uri: str | None, *keep: str | None) -> None:
        if uri and uri not in keep:
            self.storage.delete(uri)

    async def replace_file(self, user: CurrentUser, asset_id: UUID,
                           chunks: AsyncIterator[bytes], filename: str | None) -> Asset:
        filename = _clean_filename(filename)
        asset = await self.get_readable(user, asset_id)
        if asset.hash_ is None:
            raise InvalidAssetRequest("external assets have no file to replace")
        temp, mime = await self._validated_temp(chunks)
        try:
            async with self.dedup_lock:
                fresh = await AssetRepo.get_live(asset.id)  # fresh state under the lock
                if fresh is None:
                    raise AssetNotFound(str(asset.id))
                asset = fresh
                if temp.sha256 == asset.hash_:
                    self.storage.discard(temp)
                    return asset
                other = await AssetRepo.find_live_by_hash(temp.sha256)
                if other is not None and other.id != asset.id:
                    self.storage.discard(temp)
                    if not can_read(user, other):
                        raise AssetConflict(None, "upload rejected")
                    raise AssetConflict(other.id, f"identical asset {other.id} already exists")

                old_current, old_replaced = asset.uri, asset.replaced_uri
                new_uri = self.storage.commit(temp, asset.id)
                try:
                    now = _now()
                    written = await AssetRepo.update_live(
                        asset, {"uri": old_current},
                        replaced_uri=asset.uri, replaced_hash=asset.hash_, replaced_mime=asset.mime_id,
                        replaced_filename=asset.original_filename, replaced_size=asset.size, replaced_at=now,
                        uri=new_uri, hash_=temp.sha256, mime_id=mime, original_filename=filename, size=temp.size,
                        preview_status=await preview_hook.initial_preview_status(mime), preview_uri=None,
                        updated_by=user.id, updated_at=now,
                    )
                    if not written:  # binned by another process meanwhile
                        raise AssetNotFound(str(asset.id))
                except BaseException:
                    self._delete_unless_current(new_uri, old_current, old_replaced)
                    raise
        except BaseException:
            self.storage.discard(temp)  # no-op once committed
            raise
        # Previous replaced file is purged, unless it is still in use as current / replaced.
        self._delete_unless_current(old_replaced, new_uri, old_current)
        if asset.preview_status == PreviewStatus.PENDING:
            await preview_hook.schedule_preview(asset.id, temp.sha256)
        return asset

    async def restore_file(self, user: CurrentUser, asset_id: UUID) -> Asset:
        asset = await self.get_readable(user, asset_id)
        if asset.replaced_uri is None:
            raise InvalidAssetRequest("asset has no replaced file")
        async with self.dedup_lock:
            fresh = await AssetRepo.get_live(asset.id)
            if fresh is None:
                raise AssetNotFound(str(asset.id))
            asset = fresh
            if asset.replaced_uri is None:
                raise InvalidAssetRequest("asset has no replaced file")
            other = await AssetRepo.find_live_by_hash(asset.replaced_hash)
            if other is not None and other.id != asset.id:
                if not can_read(user, other):
                    raise AssetConflict(None, "upload rejected")
                raise AssetConflict(other.id, f"identical asset {other.id} already exists")
            await self._swap_replaced(user, asset)
        if asset.preview_status == PreviewStatus.PENDING:
            await preview_hook.schedule_preview(asset.id, asset.hash_)
        return asset

    @staticmethod
    async def _swap_replaced(user: CurrentUser, asset: Asset) -> None:
        """Conditional on the files read: a purge in another process may have dropped the replaced file."""
        now = _now()
        written = await AssetRepo.update_live(
            asset, {"uri": asset.uri, "replaced_uri": asset.replaced_uri},
            uri=asset.replaced_uri, hash_=asset.replaced_hash, mime_id=asset.replaced_mime,
            original_filename=asset.replaced_filename, size=asset.replaced_size,
            replaced_uri=asset.uri, replaced_hash=asset.hash_, replaced_mime=asset.mime_id,
            replaced_filename=asset.original_filename, replaced_size=asset.size, replaced_at=now,
            preview_status=await preview_hook.initial_preview_status(asset.replaced_mime), preview_uri=None,
            updated_by=user.id, updated_at=now,
        )
        if not written:
            if await AssetRepo.get_live(asset.id) is None:
                raise AssetNotFound(str(asset.id))
            raise InvalidAssetRequest("asset has no replaced file")
