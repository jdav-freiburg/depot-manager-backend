"""HTTP layer of the asset routes: logic (use cases, lifecycle, service) is mocked.

Business behaviour (dedup, visibility, restore, ...) is covered by `tests/unittest/assets/`.
"""
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from fastapi import FastAPI
import httpx
import pytest

from depot_server.api2.asset import get_asset_service, get_storage, router
from depot_server.api2.models.asset import (
    AssetInfo, AssetList, AssetPatch, ExternalAssetCreate, PreviewStatus, Visibility,
)
from depot_server.auth import CurrentUser
from depot_server.config import config
from depot_server.logic.assets.convert import AssetDelivery
from depot_server.logic.assets.errors import (
    AssetConflict, AssetNotFound, FileTooLarge, InvalidAssetRequest, UnsupportedMediaType,
)
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage
from depot_server.logic.assets.use_cases import AssetResult

from .conftest import AsUser, awaited

pytestmark = pytest.mark.asyncio

USE_CASES = "depot_server.api2.asset.use_cases"
LIFECYCLE = "depot_server.api2.asset.lifecycle"

PDF = b"%PDF-1.4\nhello\n%%EOF"
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "
SHA = "a" * 64
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)

MakeClient = Callable[..., httpx.AsyncClient]


def _info(asset_id: UUID | None = None, **overrides: Any) -> AssetInfo:
    values: dict[str, Any] = {
        "id": asset_id or uuid4(), "asset_type": "gal", "visibility": Visibility.MEMBER,
        "mimetype": "application/pdf", "sha256": SHA, "size": len(PDF), "preview_status": PreviewStatus.NONE,
        "reference_count": 0, "has_replaced_file": False, "created_at": NOW, "created_by": "u1",
        "updated_at": NOW, "updated_by": "u1",
    }
    values.update(overrides)
    return AssetInfo(**values)


def _delivery(asset_id: UUID | None = None, **overrides: Any) -> AssetDelivery:
    values: dict[str, Any] = {
        "id": asset_id or uuid4(), "uri": "file://x/y", "mime_id": "application/pdf", "hash_": SHA,
        "original_filename": "a.pdf", "preview_uri": None, "preview_status": PreviewStatus.NONE,
    }
    values.update(overrides)
    return AssetDelivery(**values)


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path)


@pytest.fixture
def service() -> MagicMock:
    return MagicMock(spec=AssetService)


@pytest.fixture
def make_client(as_user: AsUser, storage: LocalStorage, service: MagicMock) -> Iterator[MakeClient]:
    """Factory: client (given roles, or anonymous) on an app with the asset router, tmp storage and a mock service."""
    def _make(*roles: str, id: str = "u1", authenticate: bool = True) -> httpx.AsyncClient:
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_storage] = lambda: storage
        app.dependency_overrides[get_asset_service] = lambda: service
        if authenticate:
            as_user(app, *roles, id=id)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    yield _make


@pytest.fixture
def manager_c(make_client: MakeClient) -> httpx.AsyncClient:
    return make_client("manager")


@pytest.fixture
def member_c(make_client: MakeClient) -> httpx.AsyncClient:
    return make_client(id="u2")


def _upload(c: httpx.AsyncClient, data: bytes = PDF, name: str = "a.pdf", **form: str) -> Any:
    return c.post("/asset", files={"file": (name, data, "application/pdf")}, data={"asset_type": "gal", **form})


# ---- every route, for permission and error mapping tests --------------------------------------------------

_ID = uuid4()
_ITEM = uuid4()
# (method, path, request kwargs, patched logic function)
EDIT_ROUTES: list[tuple[str, str, dict[str, Any], str]] = [
    ("POST", "/asset", {"files": {"file": ("a.pdf", PDF, "application/pdf")}, "data": {"asset_type": "gal"}},
     f"{USE_CASES}.upload_asset"),
    ("POST", "/asset/external", {"json": {"url": "https://example.org/x", "asset_type": "gal"}},
     f"{USE_CASES}.add_external_asset"),
    ("PATCH", f"/asset/{_ID}", {"json": {"description": "x"}}, f"{USE_CASES}.update_asset"),
    ("PUT", f"/asset/{_ID}/file", {"files": {"file": ("b.pdf", PDF, "application/pdf")}},
     f"{USE_CASES}.replace_asset_file"),
    ("POST", f"/asset/{_ID}/file/restore", {}, f"{USE_CASES}.restore_asset_file"),
    ("DELETE", f"/asset/{_ID}", {}, f"{LIFECYCLE}.delete"),
    ("POST", f"/asset/{_ID}/restore", {}, f"{USE_CASES}.restore_asset"),
    ("PUT", f"/asset/{_ID}/item/{_ITEM}", {}, f"{LIFECYCLE}.link_item"),
    ("DELETE", f"/asset/{_ID}/item/{_ITEM}", {}, f"{LIFECYCLE}.unlink_item"),
]
READ_ROUTES: list[tuple[str, str, dict[str, Any], str]] = [
    ("GET", "/asset", {}, f"{USE_CASES}.list_assets"),
    ("GET", f"/asset/{_ID}", {}, f"{USE_CASES}.get_asset_delivery"),
    ("GET", f"/asset/{_ID}/info", {}, f"{USE_CASES}.get_asset_info"),
    ("GET", f"/asset/{_ID}/preview", {}, f"{USE_CASES}.get_asset_delivery"),
]
ALL_ROUTES = EDIT_ROUTES + READ_ROUTES


# ---- permissions -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method,path,kwargs,target", EDIT_ROUTES)
async def test_member_cannot_use_edit_routes_403(
        member_c: httpx.AsyncClient, method: str, path: str, kwargs: dict[str, Any], target: str) -> None:
    with patch(target, new_callable=AsyncMock) as logic:
        r = await member_c.request(method, path, **kwargs)
    assert r.status_code == 403
    assert "asset:edit" in r.json()["detail"]
    logic.assert_not_called()


@pytest.mark.parametrize("method,path,kwargs,target", ALL_ROUTES)
async def test_anonymous_401(make_client: MakeClient, method: str, path: str, kwargs: dict[str, Any],
                             target: str) -> None:
    with patch(target, new_callable=AsyncMock) as logic:
        r = await make_client(authenticate=False).request(method, path, **kwargs)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    logic.assert_not_called()


@pytest.mark.parametrize("path", ["/asset", f"/asset/{_ID}/info"])
async def test_member_can_read(member_c: httpx.AsyncClient, path: str) -> None:
    with patch(f"{USE_CASES}.list_assets", new_callable=AsyncMock,
               return_value=AssetList(items=[], total=0, limit=50, offset=0)), \
            patch(f"{USE_CASES}.get_asset_info", new_callable=AsyncMock, return_value=_info(_ID)):
        assert (await member_c.get(path)).status_code == 200


async def test_deleted_listing_requires_edit(member_c: httpx.AsyncClient, manager_c: httpx.AsyncClient) -> None:
    listing = AssetList(items=[], total=0, limit=50, offset=0)
    with patch(f"{USE_CASES}.list_assets", new_callable=AsyncMock, return_value=listing) as list_assets:
        assert (await member_c.get("/asset?deleted=true")).status_code == 403
        list_assets.assert_not_called()
        assert (await manager_c.get("/asset?deleted=true")).status_code == 200
        assert awaited(list_assets).args[5] is True  # deleted


# ---- error mapping -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("error,status,detail", [
    (AssetNotFound("the-id"), 404, "the-id"),
    (AssetNotFound(), 404, "AssetNotFound"),
    (InvalidAssetRequest("unknown asset type: nope"), 400, "unknown asset type: nope"),
    (FileTooLarge("upload exceeds 5 bytes"), 413, "upload exceeds 5 bytes"),
    (UnsupportedMediaType("unsupported content type: None"), 415, "unsupported content type: None"),
])
async def test_domain_errors_map_to_status(manager_c: httpx.AsyncClient, error: Exception, status: int,
                                           detail: str) -> None:
    with patch(f"{USE_CASES}.get_asset_info", new_callable=AsyncMock, side_effect=error):
        r = await manager_c.get(f"/asset/{uuid4()}/info")
    assert r.status_code == status
    assert r.json() == {"detail": detail}


async def test_conflict_maps_to_409_with_existing_id(manager_c: httpx.AsyncClient) -> None:
    existing = uuid4()
    error = AssetConflict(existing, f"identical asset {existing} already exists")
    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock, side_effect=error):
        r = await _upload(manager_c, visibility="internal")
    assert r.status_code == 409
    assert r.json() == {"detail": f"identical asset {existing} already exists", "existing_asset_id": str(existing)}


async def test_conflict_without_existing_id_is_null(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{LIFECYCLE}.delete", new_callable=AsyncMock, side_effect=AssetConflict(None, "referenced")):
        r = await manager_c.delete(f"/asset/{uuid4()}")
    assert r.status_code == 409 and r.json() == {"detail": "referenced", "existing_asset_id": None}


@pytest.mark.parametrize("method,path,kwargs,target", EDIT_ROUTES + READ_ROUTES[1:])
async def test_not_found_maps_to_404_on_every_route(
        manager_c: httpx.AsyncClient, method: str, path: str, kwargs: dict[str, Any], target: str) -> None:
    with patch(target, new_callable=AsyncMock, side_effect=AssetNotFound("gone")):
        r = await manager_c.request(method, path, **kwargs)
    assert r.status_code == 404 and r.json() == {"detail": "gone"}


async def test_unmapped_errors_are_not_swallowed(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.get_asset_info", new_callable=AsyncMock, side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            await manager_c.get(f"/asset/{uuid4()}/info")


# ---- upload ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("created,status", [(True, 201), (False, 200)])
async def test_upload_status_follows_created_flag(manager_c: httpx.AsyncClient, created: bool, status: int) -> None:
    info = _info()
    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock, return_value=AssetResult(info, created)):
        r = await _upload(manager_c)
    assert r.status_code == status
    assert r.json()["id"] == str(info.id)
    assert r.json()["mimetype"] == "application/pdf" and r.json()["size"] == len(PDF)
    assert r.json()["asset_type"] == "gal" and r.json()["visibility"] == "member"
    assert r.json()["reference_count"] == 0 and r.json()["has_replaced_file"] is False


async def test_upload_passes_form_fields_and_streams_file(manager_c: httpx.AsyncClient, service: MagicMock) -> None:
    received: list[bytes] = []
    item = uuid4()

    async def fake(svc: Any, user: Any, chunks: AsyncIterator[bytes], *args: Any) -> AssetResult:
        received.extend([c async for c in chunks])
        return AssetResult(_info(), True)

    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock, side_effect=fake) as upload:
        r = await _upload(manager_c, data=PDF * 5000, name="doc.pdf", visibility="internal",
                          description="desc", item_id=str(item))

    assert r.status_code == 201
    assert b"".join(received) == PDF * 5000 and len(received) > 1  # streamed in chunks, not read at once
    args = awaited(upload).args
    assert args[0] is service and isinstance(args[1], CurrentUser) and args[1].id == "u1"
    assert args[3:] == ("doc.pdf", "gal", Visibility.INTERNAL, "desc", item)


async def test_upload_form_defaults(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock, return_value=AssetResult(_info(), True)) as upload:
        await _upload(manager_c)
    assert awaited(upload).args[3:] == ("a.pdf", "gal", None, None, None)


@pytest.mark.parametrize("kwargs", [
    {"data": {"asset_type": "gal"}},  # no file
    {"files": {"file": ("a.pdf", PDF, "application/pdf")}},  # no asset_type
    {"files": {"file": ("a.pdf", PDF, "application/pdf")}, "data": {"asset_type": "gal", "visibility": "secret"}},
    {"files": {"file": ("a.pdf", PDF, "application/pdf")}, "data": {"asset_type": "gal", "item_id": "nope"}},
])
async def test_upload_with_invalid_form_is_422(manager_c: httpx.AsyncClient, kwargs: dict[str, Any]) -> None:
    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock) as upload:
        assert (await manager_c.post("/asset", **kwargs)).status_code == 422
    upload.assert_not_called()


# ---- external ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("created,status", [(True, 201), (False, 200)])
async def test_external_status_follows_created_flag(
        manager_c: httpx.AsyncClient, service: MagicMock, created: bool, status: int) -> None:
    info = _info(sha256=None, mimetype=None, external_url="https://example.org/x")
    with patch(f"{USE_CASES}.add_external_asset", new_callable=AsyncMock,
               return_value=AssetResult(info, created)) as add:
        r = await manager_c.post("/asset/external", json={"url": "https://example.org/x", "asset_type": "gal"})
    assert r.status_code == status and r.json()["external_url"] == "https://example.org/x"
    assert awaited(add).args[0] is service
    assert awaited(add).args[2] == ExternalAssetCreate(url="https://example.org/x", asset_type="gal")


@pytest.mark.parametrize("payload", [{}, {"url": "https://x"}, {"asset_type": "gal"},
                                     {"url": "https://x", "asset_type": "gal", "visibility": "secret"}])
async def test_external_with_invalid_body_is_422(manager_c: httpx.AsyncClient, payload: dict[str, Any]) -> None:
    with patch(f"{USE_CASES}.add_external_asset", new_callable=AsyncMock) as add:
        assert (await manager_c.post("/asset/external", json=payload)).status_code == 422
    add.assert_not_called()


async def test_external_malformed_input_maps_to_400(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.add_external_asset", new_callable=AsyncMock,
               side_effect=InvalidAssetRequest("invalid url")):
        r = await manager_c.post("/asset/external", json={"url": "ftp://x/y", "asset_type": "gal"})
    assert r.status_code == 400


# ---- listing -----------------------------------------------------------------------------------------------

async def test_list_forwards_query_parameters(manager_c: httpx.AsyncClient) -> None:
    item = uuid4()
    info = _info()
    listing = AssetList(items=[info], total=7, limit=1, offset=2)
    with patch(f"{USE_CASES}.list_assets", new_callable=AsyncMock, return_value=listing) as list_assets:
        params: dict[str, str | int] = {
            "asset_type": "gal", "visibility": "internal", "item_id": str(item), "search": "alpha",
            "deleted": "true", "limit": 1, "offset": 2}
        r = await manager_c.get("/asset", params=params)
    assert r.status_code == 200
    assert r.json()["total"] == 7 and r.json()["limit"] == 1 and r.json()["offset"] == 2
    assert [i["id"] for i in r.json()["items"]] == [str(info.id)]
    args = awaited(list_assets).args
    assert args[0].id == "u1"
    assert args[1:] == ("gal", Visibility.INTERNAL, item, "alpha", True, 1, 2)


async def test_list_defaults(manager_c: httpx.AsyncClient) -> None:
    listing = AssetList(items=[], total=0, limit=50, offset=0)
    with patch(f"{USE_CASES}.list_assets", new_callable=AsyncMock, return_value=listing) as list_assets:
        r = await manager_c.get("/asset")
    assert r.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}
    assert awaited(list_assets).args[1:] == (None, None, None, None, False, 50, 0)


@pytest.mark.parametrize("query", ["limit=201", "limit=0", "offset=-1", "visibility=secret", "item_id=nope",
                                   "deleted=maybe"])
async def test_list_with_invalid_query_is_422(manager_c: httpx.AsyncClient, query: str) -> None:
    with patch(f"{USE_CASES}.list_assets", new_callable=AsyncMock) as list_assets:
        assert (await manager_c.get(f"/asset?{query}")).status_code == 422
    list_assets.assert_not_called()


# ---- info / patch ------------------------------------------------------------------------------------------

async def test_info_passes_service_user_and_id(manager_c: httpx.AsyncClient, service: MagicMock) -> None:
    info = _info(reference_count=2, has_replaced_file=True)
    with patch(f"{USE_CASES}.get_asset_info", new_callable=AsyncMock, return_value=info) as get_info:
        r = await manager_c.get(f"/asset/{info.id}/info")
    assert r.status_code == 200 and r.json()["reference_count"] == 2 and r.json()["has_replaced_file"] is True
    assert awaited(get_info).args[0] is service and awaited(get_info).args[2] == info.id


async def test_patch_forwards_only_given_fields(manager_c: httpx.AsyncClient) -> None:
    info = _info(description=None, visibility=Visibility.INTERNAL)
    with patch(f"{USE_CASES}.update_asset", new_callable=AsyncMock, return_value=info) as update:
        r = await manager_c.patch(f"/asset/{info.id}", json={"description": None})
        explicit_null: AssetPatch = awaited(update).args[3]
        await manager_c.patch(f"/asset/{info.id}", json={"visibility": "internal"})
        only_visibility: AssetPatch = awaited(update).args[3]
    assert r.status_code == 200 and r.json()["description"] is None and r.json()["visibility"] == "internal"
    assert explicit_null.model_fields_set == {"description"}  # `description: null` clears it
    assert only_visibility.model_fields_set == {"visibility"} and only_visibility.visibility == Visibility.INTERNAL


async def test_patch_forwards_all_fields(manager_c: httpx.AsyncClient) -> None:
    info = _info()
    with patch(f"{USE_CASES}.update_asset", new_callable=AsyncMock, return_value=info) as update:
        body = {"description": "new", "visibility": "internal", "asset_type": "map"}
        r = await manager_c.patch(f"/asset/{info.id}", json=body)
    assert r.status_code == 200
    patch_arg: AssetPatch = awaited(update).args[3]
    assert (patch_arg.description, patch_arg.visibility, patch_arg.asset_type) == ("new", Visibility.INTERNAL, "map")
    assert awaited(update).args[2] == info.id


async def test_patch_invalid_type_maps_to_400(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.update_asset", new_callable=AsyncMock, side_effect=InvalidAssetRequest("unknown")):
        assert (await manager_c.patch(f"/asset/{uuid4()}", json={"asset_type": "nope"})).status_code == 400


async def test_patch_with_invalid_visibility_is_422(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.update_asset", new_callable=AsyncMock) as update:
        assert (await manager_c.patch(f"/asset/{uuid4()}", json={"visibility": "secret"})).status_code == 422
    update.assert_not_called()


# ---- file replace / restore, delete, restore, link ---------------------------------------------------------

async def test_replace_file_streams_upload_to_logic(manager_c: httpx.AsyncClient, service: MagicMock) -> None:
    info = _info(has_replaced_file=True)
    received: list[bytes] = []

    async def fake(svc: Any, user: Any, asset_id: UUID, chunks: AsyncIterator[bytes], filename: str | None
                   ) -> AssetInfo:
        received.extend([c async for c in chunks])
        return info

    with patch(f"{USE_CASES}.replace_asset_file", new_callable=AsyncMock, side_effect=fake) as replace:
        r = await manager_c.put(f"/asset/{info.id}/file", files={"file": ("b.pdf", PDF, "application/pdf")})
    assert r.status_code == 200 and r.json()["has_replaced_file"] is True
    assert b"".join(received) == PDF
    assert awaited(replace).args[0] is service
    assert awaited(replace).args[2] == info.id and awaited(replace).args[4] == "b.pdf"


async def test_replace_file_without_file_is_422(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.replace_asset_file", new_callable=AsyncMock) as replace:
        assert (await manager_c.put(f"/asset/{uuid4()}/file")).status_code == 422
    replace.assert_not_called()


async def test_restore_file_returns_asset(manager_c: httpx.AsyncClient, service: MagicMock) -> None:
    info = _info()
    with patch(f"{USE_CASES}.restore_asset_file", new_callable=AsyncMock, return_value=info) as restore:
        r = await manager_c.post(f"/asset/{info.id}/file/restore")
    assert r.status_code == 200 and r.json()["id"] == str(info.id)
    assert awaited(restore).args[0] is service and awaited(restore).args[2] == info.id


async def test_restore_file_without_replaced_maps_to_400(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.restore_asset_file", new_callable=AsyncMock,
               side_effect=InvalidAssetRequest("no replaced file")):
        assert (await manager_c.post(f"/asset/{uuid4()}/file/restore")).status_code == 400


@pytest.mark.parametrize("query,force", [("", False), ("?force=true", True), ("?force=false", False)])
async def test_delete_is_204_and_passes_force(manager_c: httpx.AsyncClient, query: str, force: bool) -> None:
    asset_id = uuid4()
    with patch(f"{LIFECYCLE}.delete", new_callable=AsyncMock, return_value=None) as delete:
        r = await manager_c.delete(f"/asset/{asset_id}{query}")
    assert r.status_code == 204 and r.content == b""
    delete.assert_awaited_once()
    assert awaited(delete).args[1:] == (asset_id, force)


async def test_restore_asset_returns_info(manager_c: httpx.AsyncClient) -> None:
    info = _info()
    with patch(f"{USE_CASES}.restore_asset", new_callable=AsyncMock, return_value=info) as restore:
        r = await manager_c.post(f"/asset/{info.id}/restore")
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert awaited(restore).args[0].id == "u1" and awaited(restore).args[1] == info.id


async def test_restore_asset_not_in_bin_maps_to_400(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.restore_asset", new_callable=AsyncMock,
               side_effect=InvalidAssetRequest("asset is not in the bin")):
        assert (await manager_c.post(f"/asset/{uuid4()}/restore")).status_code == 400


@pytest.mark.parametrize("method,target", [("PUT", f"{LIFECYCLE}.link_item"), ("DELETE", f"{LIFECYCLE}.unlink_item")])
async def test_link_and_unlink_are_204_and_pass_ids(manager_c: httpx.AsyncClient, method: str, target: str) -> None:
    asset_id, item_id = uuid4(), uuid4()
    with patch(target, new_callable=AsyncMock, return_value=None) as logic:
        r = await manager_c.request(method, f"/asset/{asset_id}/item/{item_id}")
    assert r.status_code == 204 and r.content == b""
    assert awaited(logic).args[1:] == (asset_id, item_id)


@pytest.mark.parametrize("method,path", [
    ("GET", "/asset/nope"), ("GET", "/asset/nope/info"), ("GET", "/asset/nope/preview"),
    ("PUT", f"/asset/{_ID}/item/nope"), ("DELETE", f"/asset/{_ID}/item/nope"), ("DELETE", "/asset/nope"),
])
async def test_invalid_uuid_in_path_is_422(manager_c: httpx.AsyncClient, method: str, path: str) -> None:
    assert (await manager_c.request(method, path)).status_code == 422


# ---- delivery: file content (headers, 304, redirect) -------------------------------------------------------

def _store(storage: LocalStorage, asset_id: UUID, name: str, data: bytes) -> str:
    target = storage.root / str(asset_id) / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return f"file://{asset_id}/{name}"


async def test_download_etag_304_and_versioned_cache(manager_c: httpx.AsyncClient, storage: LocalStorage,
                                                     service: MagicMock) -> None:
    asset_id = uuid4()
    delivery = _delivery(asset_id, uri=_store(storage, asset_id, SHA, PDF))
    with patch(f"{USE_CASES}.get_asset_delivery", new_callable=AsyncMock, return_value=delivery) as get_delivery:
        r = await manager_c.get(f"/asset/{asset_id}")
        assert r.status_code == 200 and r.content == PDF
        etag = r.headers["etag"]
        assert etag == f'"{SHA}"' and "immutable" not in r.headers["cache-control"]
        assert r.headers["content-type"] == "application/pdf"
        r304 = await manager_c.get(f"/asset/{asset_id}", headers={"If-None-Match": etag})
        assert r304.status_code == 304
        rv = await manager_c.get(f"/asset/{asset_id}?v={SHA}&download=true")
        assert "immutable" in rv.headers["cache-control"]
        assert rv.headers["content-disposition"].startswith("attachment")
    assert awaited(get_delivery).args[0] is service and awaited(get_delivery).args[2] == asset_id


async def test_external_asset_redirects(manager_c: httpx.AsyncClient) -> None:
    delivery = _delivery(uri="https://example.org/x", mime_id=None, hash_=None)
    with patch(f"{USE_CASES}.get_asset_delivery", new_callable=AsyncMock, return_value=delivery):
        d = await manager_c.get(f"/asset/{delivery.id}")
    assert d.status_code == 302 and d.headers["location"] == "https://example.org/x"


async def test_download_of_missing_file_is_404(manager_c: httpx.AsyncClient) -> None:
    delivery = _delivery(uri=f"file://{uuid4()}/{SHA}")
    with patch(f"{USE_CASES}.get_asset_delivery", new_callable=AsyncMock, return_value=delivery):
        r = await manager_c.get(f"/asset/{delivery.id}")
    assert r.status_code == 404


# ---- delivery: preview -------------------------------------------------------------------------------------

def _preview_delivery(storage: LocalStorage, status: PreviewStatus = PreviewStatus.READY) -> AssetDelivery:
    asset_id = uuid4()
    preview_uri = _store(storage, asset_id, f"preview-{SHA}.webp", WEBP)
    return _delivery(asset_id, preview_uri=preview_uri, preview_status=status)


async def test_preview_endpoint_serves_ready(manager_c: httpx.AsyncClient, storage: LocalStorage) -> None:
    delivery = _preview_delivery(storage)
    with patch(f"{USE_CASES}.get_asset_delivery", new_callable=AsyncMock, return_value=delivery):
        r = await manager_c.get(f"/asset/{delivery.id}/preview")
        assert r.status_code == 200 and r.content == WEBP
        assert r.headers["content-type"] == "image/webp"
        assert r.headers["etag"] == f'"{SHA}-preview"' and "immutable" not in r.headers["cache-control"]
        r304 = await manager_c.get(f"/asset/{delivery.id}/preview", headers={"If-None-Match": f'"{SHA}-preview"'})
        assert r304.status_code == 304
        rv = await manager_c.get(f"/asset/{delivery.id}/preview?v={SHA}")
        assert "immutable" in rv.headers["cache-control"]


@pytest.mark.parametrize("status", [PreviewStatus.NONE, PreviewStatus.PENDING, PreviewStatus.FAILED])
async def test_preview_endpoint_404_unless_ready(manager_c: httpx.AsyncClient, storage: LocalStorage,
                                                 status: PreviewStatus) -> None:
    delivery = _preview_delivery(storage, status)
    with patch(f"{USE_CASES}.get_asset_delivery", new_callable=AsyncMock, return_value=delivery):
        assert (await manager_c.get(f"/asset/{delivery.id}/preview")).status_code == 404


# ---- request body cap (applies before authentication) ------------------------------------------------------

MIB = 1024 * 1024


def _multipart(size: int, sent: list[int]) -> tuple[dict[str, str], AsyncIterator[bytes], int]:
    """Headers and lazily generated multipart body; `sent` collects what the server actually pulled."""
    head = (b'--b\r\nContent-Disposition: form-data; name="asset_type"\r\n\r\ngal\r\n'
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
            b'Content-Type: application/pdf\r\n\r\n')
    tail = b"\r\n--b--\r\n"

    async def body() -> AsyncIterator[bytes]:
        for part in (head, *[b"x" * 65536] * (size // 65536), tail):
            sent.append(len(part))
            yield part
    total = len(head) + size // 65536 * 65536 + len(tail)
    return {"Content-Type": "multipart/form-data; boundary=b"}, body(), total


@pytest.fixture
def limit_1mb(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config.assets, "max_upload_mb", 1)


@pytest.mark.parametrize("method,path", [("POST", "/asset"), ("PUT", f"/asset/{uuid4()}/file")])
async def test_oversized_body_with_content_length_413_unread(
        make_client: MakeClient, limit_1mb: None, method: str, path: str) -> None:
    c, sent = make_client(authenticate=False), list[int]()
    headers, body, total = _multipart(10 * MIB, sent)
    r = await c.request(method, path, content=body, headers={**headers, "Content-Length": str(total)})
    assert r.status_code == 413 and "detail" in r.json() and sent == []


@pytest.mark.parametrize("content_type", [None, "application/x-www-form-urlencoded"])
async def test_oversized_chunked_body_413_not_fully_read(
        make_client: MakeClient, limit_1mb: None, content_type: str | None) -> None:
    c, sent = make_client(authenticate=False), list[int]()
    headers, body, _ = _multipart(10 * MIB, sent)
    if content_type:
        headers["Content-Type"] = content_type
    r = await c.post("/asset", content=body, headers=headers)
    assert r.status_code == 413 and "detail" in r.json()
    assert sum(sent) < 3 * MIB


async def test_body_below_cap_reaches_auth(make_client: MakeClient, limit_1mb: None) -> None:
    c, sent = make_client(authenticate=False), list[int]()
    headers, body, total = _multipart(MIB, sent)  # file at the limit: multipart overhead must not trip the cap
    r = await c.post("/asset", content=body, headers=headers)
    assert r.status_code == 401 and sum(sent) == total


async def test_file_too_large_from_logic_maps_to_413(manager_c: httpx.AsyncClient) -> None:
    with patch(f"{USE_CASES}.upload_asset", new_callable=AsyncMock, side_effect=FileTooLarge("upload exceeds 0")):
        assert (await _upload(manager_c)).status_code == 413
