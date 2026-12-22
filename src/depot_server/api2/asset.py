from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import HTTPException
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.types import Message

from depot_server.auth import CurrentUser, Permission, get_current_user, require
from depot_server.config import config
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import Visibility
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic.assets import lifecycle
from depot_server.logic.assets.access import readable_visibilities
from depot_server.logic.assets.errors import (
    AssetConflict, AssetNotFound, FileTooLarge, InvalidAssetRequest, UnsupportedMediaType,
)
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage

from .asset_delivery import asset_response, preview_response
from .models.asset import AssetInfo, AssetList, AssetPatch, ExternalAssetCreate

CHUNK_SIZE = 64 * 1024
# Allowance for multipart framing and the other form fields on top of the file size limit.
BODY_OVERHEAD = 1024 * 1024


def max_body_bytes() -> int:
    """Read per request, so config changes (and tests) take effect."""
    return config.assets.max_upload_mb * 1024 * 1024 + BODY_OVERHEAD


_ERROR_STATUS: dict[type[Exception], int] = {
    AssetNotFound: 404,
    InvalidAssetRequest: 400,
    FileTooLarge: 413,
    UnsupportedMediaType: 415,
}


def _error_response(exc: Exception) -> JSONResponse | None:
    if isinstance(exc, AssetConflict):
        return JSONResponse({"detail": exc.detail,
                             "existing_asset_id": str(exc.existing_id) if exc.existing_id else None},
                            status_code=409)
    for kind, status in _ERROR_STATUS.items():
        if isinstance(exc, kind):
            return JSONResponse({"detail": str(exc) or kind.__name__}, status_code=status)
    return None


def _limit_body(request: Request) -> Request:
    """FastAPI parses (and spools) the whole body before any dependency, auth included, runs: cap its size.

    Applies to every body type: a urlencoded form is even buffered in memory.
    """
    limit = max_body_bytes()
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        declared = None
    if declared is not None and declared > limit:
        raise FileTooLarge(f"request body exceeds {limit} bytes")
    received = 0
    receive = request.receive

    async def limited_receive() -> Message:
        nonlocal received
        message = await receive()
        if message["type"] == "http.request":
            received += len(message.get("body", b""))
            if received > limit:
                # Raised while FastAPI reads the body: an HTTPException passes through its body parsing as is.
                raise HTTPException(status_code=413, detail=f"request body exceeds {limit} bytes")
        return message

    return Request(request.scope, limited_receive, request._send)


class AssetRoute(APIRoute):
    """Maps asset domain errors to HTTP responses (the router has no app-level handlers in tests)
    and caps the request body size."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def wrapped(request: Request) -> Response:
            try:
                return await handler(_limit_body(request))
            except Exception as exc:
                response = _error_response(exc)
                if response is None:
                    raise
                return response

        return wrapped


router = APIRouter(route_class=AssetRoute)


def get_storage() -> LocalStorage:
    return LocalStorage(config.assets.storage_path)


def get_asset_service(storage: LocalStorage = Depends(get_storage)) -> AssetService:
    return AssetService(storage, config.assets)


Service = Annotated[AssetService, Depends(get_asset_service)]
Storage = Annotated[LocalStorage, Depends(get_storage)]
User = Annotated[CurrentUser, Depends(get_current_user)]
Editor = Depends(require(Permission.ASSET_EDIT))


async def asset_info(asset: Asset) -> AssetInfo:
    await asset.fetch_related("asset_type")
    external = asset.uri if asset.hash_ is None else None
    return AssetInfo(
        id=asset.id, asset_type=asset.asset_type.name, visibility=asset.visibility,
        mimetype=asset.mime_id, sha256=asset.hash_, size=asset.size,
        original_filename=asset.original_filename, description=asset.description,
        external_url=external, preview_status=asset.preview_status,
        reference_count=await lifecycle.reference_count(asset),
        has_replaced_file=asset.replaced_uri is not None, deleted_at=asset.deleted_at,
        created_at=asset.created_at, created_by=asset.created_by,
        updated_at=asset.updated_at, updated_by=asset.updated_by,
    )


async def _chunks(file: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await file.read(CHUNK_SIZE):
        yield chunk


@router.get("/asset", dependencies=[Depends(get_current_user)])
async def list_assets(
        user: User,
        asset_type: str | None = None,
        visibility: Visibility | None = None,
        item_id: UUID | None = None,
        search: str | None = None,
        deleted: bool = False,
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
) -> AssetList:
    if deleted and not user.has(Permission.ASSET_EDIT):
        raise HTTPException(status_code=403, detail="Listing deleted assets requires asset:edit")
    visibilities = readable_visibilities(user)
    if visibility is not None:
        visibilities &= {visibility}
    rows, total = await AssetRepo.list_filtered(visibilities, asset_type, item_id, search, deleted, limit, offset)
    return AssetList(items=[await asset_info(a) for a in rows], total=total, limit=limit, offset=offset)


@router.post("/asset", dependencies=[Editor])
async def upload_asset(
        user: User, service: Service, response: Response,
        file: UploadFile,
        asset_type: Annotated[str, Form()],
        visibility: Annotated[Visibility | None, Form()] = None,
        description: Annotated[str | None, Form()] = None,
        item_id: Annotated[UUID | None, Form()] = None,
) -> AssetInfo:
    result = await service.upload(user, _chunks(file), file.filename, asset_type, visibility, description, item_id)
    response.status_code = 201 if result.created else 200
    return await asset_info(result.asset)


@router.post("/asset/external", dependencies=[Editor])
async def add_external_asset(user: User, service: Service, response: Response,
                             payload: ExternalAssetCreate) -> AssetInfo:
    result = await service.add_external(user, payload.url, payload.asset_type, payload.visibility,
                                        payload.description, payload.item_id)
    response.status_code = 201 if result.created else 200
    return await asset_info(result.asset)


@router.get("/asset/{asset_id}", dependencies=[Depends(get_current_user)], response_model=None)
async def get_asset_content(request: Request, user: User, service: Service, storage: Storage, asset_id: UUID,
                            v: str | None = None, download: bool = False) -> Response:
    asset = await service.get_readable(user, asset_id)
    return asset_response(request, asset, storage, download, v)


@router.get("/asset/{asset_id}/info", dependencies=[Depends(get_current_user)])
async def get_asset_info(user: User, service: Service, asset_id: UUID) -> AssetInfo:
    return await asset_info(await service.get_readable(user, asset_id))


@router.get("/asset/{asset_id}/preview", dependencies=[Depends(get_current_user)], response_model=None)
async def get_asset_preview(request: Request, user: User, service: Service, storage: Storage, asset_id: UUID,
                            v: str | None = None) -> Response:
    asset = await service.get_readable(user, asset_id)
    return preview_response(request, asset, storage, v)


@router.patch("/asset/{asset_id}", dependencies=[Editor])
async def patch_asset(user: User, service: Service, asset_id: UUID, patch: AssetPatch) -> AssetInfo:
    fields = patch.model_fields_set
    asset = await service.update(
        user, asset_id,
        description=patch.description if "description" in fields else ...,  # type: ignore[arg-type]
        visibility=patch.visibility, asset_type=patch.asset_type,
    )
    return await asset_info(asset)


@router.put("/asset/{asset_id}/file", dependencies=[Editor])
async def replace_asset_file(user: User, service: Service, asset_id: UUID, file: UploadFile) -> AssetInfo:
    asset = await service.replace_file(user, asset_id, _chunks(file), file.filename)
    return await asset_info(asset)


@router.post("/asset/{asset_id}/file/restore", dependencies=[Editor])
async def restore_asset_file(user: User, service: Service, asset_id: UUID) -> AssetInfo:
    return await asset_info(await service.restore_file(user, asset_id))


@router.delete("/asset/{asset_id}", dependencies=[Editor], status_code=204)
async def delete_asset(user: User, asset_id: UUID, force: bool = False) -> None:
    await lifecycle.delete(user, asset_id, force)


@router.post("/asset/{asset_id}/restore", dependencies=[Editor])
async def restore_asset(user: User, asset_id: UUID) -> AssetInfo:
    return await asset_info(await lifecycle.restore(user, asset_id))


@router.put("/asset/{asset_id}/item/{item_id}", dependencies=[Editor], status_code=204)
async def link_asset_item(user: User, asset_id: UUID, item_id: UUID) -> None:
    await lifecycle.link_item(user, asset_id, item_id)


@router.delete("/asset/{asset_id}/item/{item_id}", dependencies=[Editor], status_code=204)
async def unlink_asset_item(user: User, asset_id: UUID, item_id: UUID) -> None:
    await lifecycle.unlink_item(user, asset_id, item_id)
