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
from depot_server.logic.assets import lifecycle, use_cases
from depot_server.logic.assets.errors import (
    AssetConflict, AssetNotFound, FileTooLarge, InvalidAssetRequest, UnsupportedMediaType,
)
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage

from .asset_delivery import asset_response, preview_response
from .models.asset import AssetInfo, AssetList, AssetPatch, ExternalAssetCreate, Visibility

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
    return await use_cases.list_assets(user, asset_type, visibility, item_id, search, deleted, limit, offset)


@router.post("/asset", dependencies=[Editor])
async def upload_asset(
        user: User, service: Service, response: Response,
        file: UploadFile,
        asset_type: Annotated[str, Form()],
        visibility: Annotated[Visibility | None, Form()] = None,
        description: Annotated[str | None, Form()] = None,
        item_id: Annotated[UUID | None, Form()] = None,
) -> AssetInfo:
    result = await use_cases.upload_asset(service, user, _chunks(file), file.filename, asset_type, visibility,
                                          description, item_id)
    response.status_code = 201 if result.created else 200
    return result.info


@router.post("/asset/external", dependencies=[Editor])
async def add_external_asset(user: User, service: Service, response: Response,
                             payload: ExternalAssetCreate) -> AssetInfo:
    result = await use_cases.add_external_asset(service, user, payload)
    response.status_code = 201 if result.created else 200
    return result.info


@router.get("/asset/{asset_id}", dependencies=[Depends(get_current_user)], response_model=None)
async def get_asset_content(request: Request, user: User, service: Service, storage: Storage, asset_id: UUID,
                            v: str | None = None, download: bool = False) -> Response:
    asset = await use_cases.get_asset_delivery(service, user, asset_id)
    return asset_response(request, asset, storage, download, v)


@router.get("/asset/{asset_id}/info", dependencies=[Depends(get_current_user)])
async def get_asset_info(user: User, service: Service, asset_id: UUID) -> AssetInfo:
    return await use_cases.get_asset_info(service, user, asset_id)


@router.get("/asset/{asset_id}/preview", dependencies=[Depends(get_current_user)], response_model=None)
async def get_asset_preview(request: Request, user: User, service: Service, storage: Storage, asset_id: UUID,
                            v: str | None = None) -> Response:
    asset = await use_cases.get_asset_delivery(service, user, asset_id)
    return preview_response(request, asset, storage, v)


@router.patch("/asset/{asset_id}", dependencies=[Editor])
async def patch_asset(user: User, service: Service, asset_id: UUID, patch: AssetPatch) -> AssetInfo:
    return await use_cases.update_asset(service, user, asset_id, patch)


@router.put("/asset/{asset_id}/file", dependencies=[Editor])
async def replace_asset_file(user: User, service: Service, asset_id: UUID, file: UploadFile) -> AssetInfo:
    return await use_cases.replace_asset_file(service, user, asset_id, _chunks(file), file.filename)


@router.post("/asset/{asset_id}/file/restore", dependencies=[Editor])
async def restore_asset_file(user: User, service: Service, asset_id: UUID) -> AssetInfo:
    return await use_cases.restore_asset_file(service, user, asset_id)


@router.delete("/asset/{asset_id}", dependencies=[Editor], status_code=204)
async def delete_asset(user: User, asset_id: UUID, force: bool = False) -> None:
    await lifecycle.delete(user, asset_id, force)


@router.post("/asset/{asset_id}/restore", dependencies=[Editor])
async def restore_asset(user: User, asset_id: UUID) -> AssetInfo:
    return await use_cases.restore_asset(user, asset_id)


@router.put("/asset/{asset_id}/item/{item_id}", dependencies=[Editor], status_code=204)
async def link_asset_item(user: User, asset_id: UUID, item_id: UUID) -> None:
    await lifecycle.link_item(user, asset_id, item_id)


@router.delete("/asset/{asset_id}/item/{item_id}", dependencies=[Editor], status_code=204)
async def unlink_asset_item(user: User, asset_id: UUID, item_id: UUID) -> None:
    await lifecycle.unlink_item(user, asset_id, item_id)
