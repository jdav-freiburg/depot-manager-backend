from uuid import UUID

from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo


def schedule_preview(asset_id: UUID, sha256: str) -> None:
    """No-op in step A. Step B replaces this to enqueue preview generation.

    Callers must use it via the module (``preview_hook.schedule_preview``) so it can be patched.
    """


async def initial_preview_status(mime: str | None) -> PreviewStatus:
    if mime is None:
        return PreviewStatus.NONE
    mt = await MimeTypeRepo.get_by_mime(mime)
    return PreviewStatus.PENDING if mt is not None and mt.preview else PreviewStatus.NONE
