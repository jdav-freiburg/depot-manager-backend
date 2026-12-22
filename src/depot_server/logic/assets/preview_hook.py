import logging
from uuid import UUID

from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo

_logger = logging.getLogger(__name__)


def schedule_preview(asset_id: UUID, sha256: str) -> None:
    """Enqueue preview generation for the asset's file `sha256`.

    Never raises: a broker outage must not fail the upload; the preview then stays `pending`.
    Callers must use it via the module (``preview_hook.schedule_preview``) so it can be patched.
    """
    from depot_server.worker import app  # lazy: the worker imports logic.assets, so a top-level import is a cycle

    try:
        app.send_task("asset.generate_preview", args=[str(asset_id), sha256], retry=False)
    except Exception:
        _logger.exception("could not enqueue preview for asset %s; it stays pending", asset_id)


async def initial_preview_status(mime: str | None) -> PreviewStatus:
    if mime is None:
        return PreviewStatus.NONE
    mt = await MimeTypeRepo.get_by_mime(mime)
    return PreviewStatus.PENDING if mt is not None and mt.preview else PreviewStatus.NONE
