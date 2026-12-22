import asyncio
import logging
import os
import warnings
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image, ImageOps

from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo
from depot_server.logic.assets.sniff import is_external
from depot_server.logic.assets.storage import LocalStorage

_logger = logging.getLogger(__name__)

PREVIEW_MAX_EDGE = 400
_PREVIEW_PREFIX = "preview-"


def _render(source: Path, target: Path) -> None:
    """Blocking: write a WebP thumbnail of `source` to `target` (via temp file + rename)."""
    tmp = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        # MAX_IMAGE_PIXELS stays at its default (decompression bomb guard); between 1x and 2x Pillow only
        # warns, so turn that warning into an error as well.
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail((PREVIEW_MAX_EDGE, PREVIEW_MAX_EDGE))
                img.save(tmp, "WEBP")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _remove_other_previews(asset_dir: Path, keep: set[str]) -> None:
    for path in asset_dir.glob(f"{_PREVIEW_PREFIX}*"):
        if path.name not in keep:
            path.unlink(missing_ok=True)


async def generate_preview(storage: LocalStorage, asset_id: UUID, sha256: str) -> PreviewStatus:
    """Generate the thumbnail for the asset's file `sha256`; returns the resulting (or unchanged) status.

    Does nothing if the asset is gone, binned, external or its file changed meanwhile."""
    asset = await AssetRepo.get_live(asset_id)
    if asset is None or asset.hash_ != sha256 or is_external(asset.uri):
        return asset.preview_status if asset is not None else PreviewStatus.NONE

    mime = await MimeTypeRepo.get_by_mime(asset.mime_id) if asset.mime_id else None
    if mime is None or not mime.preview:
        await AssetRepo.set_preview_if_hash(asset_id, sha256, PreviewStatus.NONE, None)
        return PreviewStatus.NONE

    name = f"{_PREVIEW_PREFIX}{sha256}.webp"
    uri = f"file://{asset_id}/{name}"
    target = storage.path_for(uri)
    status = PreviewStatus.READY
    try:
        await asyncio.to_thread(_render, storage.path_for(asset.uri), target)
    except Exception:  # Pillow raises many types on broken input (SyntaxError, struct.error, EOFError, ...)
        _logger.warning("preview for asset %s failed", asset_id, exc_info=True)
        status = PreviewStatus.FAILED

    written = await AssetRepo.set_preview_if_hash(
        asset_id, sha256, status, uri if status == PreviewStatus.READY else None)
    if not written:  # file replaced / asset binned while rendering: our result is stale
        target.unlink(missing_ok=True)
        current = await AssetRepo.get_live(asset_id)
        return current.preview_status if current is not None else PreviewStatus.NONE
    if status == PreviewStatus.READY:
        # keep the preview of whatever hash is current now: a newer task may have finished meanwhile
        current = await AssetRepo.get_any(asset_id)
        keep = {name, f"{_PREVIEW_PREFIX}{current.hash_}.webp" if current is not None else name}
        await asyncio.to_thread(_remove_other_previews, target.parent, keep)
    return status
