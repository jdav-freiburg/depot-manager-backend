import asyncio
import logging
from uuid import UUID

from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo

_logger = logging.getLogger(__name__)


def _send(asset_id: UUID, sha256: str) -> None:
    from depot_server.worker import app  # lazy: the worker imports logic.assets, so a top-level import is a cycle

    # Bound only the producer connection: no connection retries, 2 s connect timeout (the worker is unaffected).
    with app.connection_for_write(transport_options={"max_retries": 0, "socket_connect_timeout": 2}) as conn:
        app.send_task("asset.generate_preview", args=[str(asset_id), sha256], connection=conn, retry=False)


async def schedule_preview(asset_id: UUID, sha256: str) -> None:
    """Enqueue preview generation for the asset's file `sha256`.

    Never raises: a broker outage must not fail the upload; the preview then stays `pending`.
    The blocking send runs in a thread so it cannot stall the event loop.
    Callers must use it via the module (``preview_hook.schedule_preview``) so it can be patched.
    """
    try:
        await asyncio.to_thread(_send, asset_id, sha256)
    except Exception:
        _logger.exception("could not enqueue preview for asset %s; it stays pending", asset_id)


async def initial_preview_status(mime: str | None) -> PreviewStatus:
    if mime is None:
        return PreviewStatus.NONE
    mt = await MimeTypeRepo.get_by_mime(mime)
    return PreviewStatus.PENDING if mt is not None and mt.preview else PreviewStatus.NONE
