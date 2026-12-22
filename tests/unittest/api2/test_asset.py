from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from depot_server.api2.asset import get_asset_service, get_storage, router
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"
PDF2 = b"%PDF-1.4\nother\n%%EOF"
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 20


@pytest.fixture
def make_client(as_user, seeded):
    """Factory: authenticated client (given roles) on an app sharing one tmp storage and the test DB."""
    storage = LocalStorage(seeded.storage_path)
    service = AssetService(storage, seeded)
    clients: list[httpx.AsyncClient] = []

    def _make(*roles: str, id: str = "u1", authenticate: bool = True) -> httpx.AsyncClient:
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_storage] = lambda: storage
        app.dependency_overrides[get_asset_service] = lambda: service
        if authenticate:
            as_user(app, *roles, id=id)
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
        clients.append(c)
        return c

    yield _make


@pytest_asyncio.fixture
async def manager_c(make_client):
    return make_client("manager")


@pytest_asyncio.fixture
async def member_c(make_client):
    return make_client(id="u2")


async def upload(c, data=PDF, atype="gal", name="a.pdf", **form):
    return await c.post("/asset", files={"file": (name, data, "application/pdf")},
                        data={"asset_type": atype, **form})


async def test_upload_201_then_200_on_duplicate(manager_c):
    r1 = await upload(manager_c)
    assert r1.status_code == 201
    body = r1.json()
    assert body["mimetype"] == "application/pdf" and body["size"] == len(PDF)
    assert body["asset_type"] == "gal" and body["visibility"] == "member"
    assert body["reference_count"] == 0 and body["has_replaced_file"] is False
    r2 = await upload(manager_c)
    assert r2.status_code == 200 and r2.json()["id"] == body["id"]


async def test_upload_internal_over_member_returns_409_with_id(manager_c):
    first = (await upload(manager_c)).json()
    r = await upload(manager_c, visibility="internal")
    assert r.status_code == 409
    assert r.json()["existing_asset_id"] == first["id"] and "detail" in r.json()


async def test_conflict_without_existing_id_is_null(manager_c, make_item):
    a = (await upload(manager_c)).json()
    item = await make_item()
    assert (await manager_c.put(f"/asset/{a['id']}/item/{item.id}")).status_code == 204
    r = await manager_c.delete(f"/asset/{a['id']}")
    assert r.status_code == 409 and r.json()["existing_asset_id"] is None


async def test_member_cannot_upload_403(member_c):
    assert (await upload(member_c)).status_code == 403


async def test_anonymous_401(make_client):
    c = make_client(authenticate=False)
    assert (await c.get("/asset")).status_code == 401


async def test_upload_bad_type_and_content(manager_c):
    assert (await upload(manager_c, data=b"MZ\x90\x00 exe")).status_code == 415
    assert (await upload(manager_c, atype="nope")).status_code == 400


async def test_upload_too_large_413(manager_c, assets_cfg):
    assets_cfg.max_upload_mb = 0
    assert (await upload(manager_c)).status_code == 413


async def test_download_etag_304_and_versioned_cache(manager_c):
    a = (await upload(manager_c)).json()
    r = await manager_c.get(f"/asset/{a['id']}")
    assert r.status_code == 200 and r.content == PDF
    etag = r.headers["etag"]
    assert etag == f'"{a["sha256"]}"' and "immutable" not in r.headers["cache-control"]
    r304 = await manager_c.get(f"/asset/{a['id']}", headers={"If-None-Match": etag})
    assert r304.status_code == 304
    rv = await manager_c.get(f"/asset/{a['id']}?v={a['sha256']}&download=true")
    assert "immutable" in rv.headers["cache-control"]
    assert rv.headers["content-disposition"].startswith("attachment")


async def test_external_asset_redirects(manager_c):
    r = await manager_c.post("/asset/external", json={"url": "https://example.org/x", "asset_type": "gal"})
    assert r.status_code == 201 and r.json()["external_url"] == "https://example.org/x"
    again = await manager_c.post("/asset/external", json={"url": "https://example.org/x", "asset_type": "gal"})
    assert again.status_code == 200
    d = await manager_c.get(f"/asset/{r.json()['id']}")
    assert d.status_code == 302 and d.headers["location"] == "https://example.org/x"
    bad = await manager_c.post("/asset/external", json={"url": "ftp://x/y", "asset_type": "gal"})
    assert bad.status_code == 400


async def test_member_never_sees_internal_anywhere(manager_c, member_c, make_item):
    item = await make_item()
    a = (await upload(manager_c, visibility="internal", item_id=str(item.id))).json()
    assert a["reference_count"] == 1
    pub = (await upload(manager_c, data=PDF2, item_id=str(item.id))).json()
    assert (await member_c.get(f"/asset/{a['id']}")).status_code == 404
    assert (await member_c.get(f"/asset/{a['id']}/info")).status_code == 404
    lst = (await member_c.get("/asset")).json()
    assert [i["id"] for i in lst["items"]] == [pub["id"]] and lst["total"] == 1
    by_item = (await member_c.get(f"/asset?item_id={item.id}")).json()
    assert [i["id"] for i in by_item["items"]] == [pub["id"]] and by_item["total"] == 1
    forced = (await member_c.get("/asset?visibility=internal")).json()
    assert forced["items"] == [] and forced["total"] == 0
    assert (await manager_c.get("/asset")).json()["total"] == 2
    for r in (await member_c.patch(f"/asset/{a['id']}", json={"description": "x"}),
              await member_c.get(f"/asset/{a['id']}/item/{item.id}")):
        assert r.status_code in (403, 404, 405)


async def test_list_filters_and_paging(manager_c):
    await upload(manager_c, description="alpha")
    await upload(manager_c, data=PNG, atype="gal", name="b.png", description="beta")
    r = (await manager_c.get("/asset?search=alpha")).json()
    assert r["total"] == 1 and r["limit"] == 50 and r["offset"] == 0
    r = (await manager_c.get("/asset?limit=1&offset=1")).json()
    assert len(r["items"]) == 1 and r["total"] == 2
    assert (await manager_c.get("/asset?limit=201")).status_code == 422


async def test_patch_asset(manager_c):
    a = (await upload(manager_c)).json()
    r = await manager_c.patch(f"/asset/{a['id']}", json={"description": "new", "visibility": "internal"})
    assert r.status_code == 200 and r.json()["description"] == "new" and r.json()["visibility"] == "internal"
    r = await manager_c.patch(f"/asset/{a['id']}", json={"asset_type": "nope"})
    assert r.status_code == 400
    r = await manager_c.patch(f"/asset/{a['id']}", json={"description": None})
    assert r.json()["description"] is None and r.json()["visibility"] == "internal"


async def test_delete_referenced_409_force_204(manager_c, make_item):
    item = await make_item()
    a = (await upload(manager_c, item_id=str(item.id))).json()
    assert (await manager_c.delete(f"/asset/{a['id']}")).status_code == 409
    assert (await manager_c.delete(f"/asset/{a['id']}?force=true")).status_code == 204
    assert (await manager_c.get(f"/asset/{a['id']}/info")).status_code == 404


async def test_restore_and_file_restore(manager_c):
    a = (await upload(manager_c)).json()
    r = await manager_c.put(f"/asset/{a['id']}/file", files={"file": ("b.pdf", PDF2, "application/pdf")})
    assert r.status_code == 200 and r.json()["has_replaced_file"] is True and r.json()["sha256"] != a["sha256"]
    r = await manager_c.post(f"/asset/{a['id']}/file/restore")
    assert r.status_code == 200 and r.json()["sha256"] == a["sha256"]
    assert (await manager_c.post(f"/asset/{a['id']}/file/restore")).status_code == 200
    assert (await manager_c.delete(f"/asset/{a['id']}")).status_code == 204
    r = await manager_c.post(f"/asset/{a['id']}/restore")
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert (await manager_c.post(f"/asset/{a['id']}/restore")).status_code == 400
    assert (await manager_c.post(f"/asset/{uuid4()}/restore")).status_code == 404


async def test_file_restore_without_replaced_400(manager_c):
    a = (await upload(manager_c)).json()
    assert (await manager_c.post(f"/asset/{a['id']}/file/restore")).status_code == 400


async def test_link_unlink_item(manager_c, make_item):
    item, other = await make_item(), await make_item()
    a = (await upload(manager_c)).json()
    assert (await manager_c.put(f"/asset/{a['id']}/item/{item.id}")).status_code == 204
    assert (await manager_c.put(f"/asset/{a['id']}/item/{item.id}")).status_code == 204
    assert (await manager_c.put(f"/asset/{a['id']}/item/{other.id}")).status_code == 204
    assert (await manager_c.get(f"/asset/{a['id']}/info")).json()["reference_count"] == 2
    assert (await manager_c.delete(f"/asset/{a['id']}/item/{item.id}")).status_code == 204
    assert (await manager_c.get(f"/asset/{a['id']}/info")).status_code == 200
    assert (await manager_c.delete(f"/asset/{a['id']}/item/{other.id}")).status_code == 204
    assert (await manager_c.get(f"/asset/{a['id']}/info")).status_code == 404
    assert (await manager_c.put(f"/asset/{a['id']}/item/{uuid4()}")).status_code == 404


async def test_deleted_listing_requires_edit(member_c, manager_c):
    assert (await member_c.get("/asset?deleted=true")).status_code == 403
    a = (await upload(manager_c)).json()
    await manager_c.delete(f"/asset/{a['id']}")
    r = (await manager_c.get("/asset?deleted=true")).json()
    assert [i["id"] for i in r["items"]] == [a["id"]] and r["items"][0]["deleted_at"] is not None


async def test_unknown_asset_404(manager_c):
    assert (await manager_c.get(f"/asset/{uuid4()}")).status_code == 404


async def test_unlink_never_linked_item_204_keeps_asset(manager_c, make_item):
    item = await make_item()
    a = (await upload(manager_c)).json()
    assert (await manager_c.delete(f"/asset/{a['id']}/item/{item.id}")).status_code == 204
    assert (await manager_c.get(f"/asset/{a['id']}/info")).status_code == 200


async def test_malformed_input_400(manager_c):
    r = await manager_c.post("/asset/external", json={"url": "http://[x", "asset_type": "gal"})
    assert r.status_code == 400
    assert (await upload(manager_c, description="a\0b")).status_code == 400


MIB = 1024 * 1024


def _multipart(size: int, sent: list[int]):
    """Headers and lazily generated multipart body; `sent` collects what the server actually pulled."""
    head = (b'--b\r\nContent-Disposition: form-data; name="asset_type"\r\n\r\ngal\r\n'
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
            b'Content-Type: application/pdf\r\n\r\n')
    tail = b"\r\n--b--\r\n"

    async def body():
        for part in (head, *[b"x" * 65536] * (size // 65536), tail):
            sent.append(len(part))
            yield part
    total = len(head) + size // 65536 * 65536 + len(tail)
    return {"Content-Type": "multipart/form-data; boundary=b"}, body(), total


@pytest.fixture
def limit_1mb(monkeypatch):
    from depot_server.config import config
    monkeypatch.setattr(config.assets, "max_upload_mb", 1)


@pytest.mark.parametrize("method,path", [("POST", "/asset"), ("PUT", f"/asset/{uuid4()}/file")])
async def test_oversized_body_with_content_length_413_unread(make_client, limit_1mb, method, path):
    c, sent = make_client(authenticate=False), []
    headers, body, total = _multipart(10 * MIB, sent)
    r = await c.request(method, path, content=body, headers={**headers, "Content-Length": str(total)})
    assert r.status_code == 413 and "detail" in r.json() and sent == []


@pytest.mark.parametrize("content_type", [None, "application/x-www-form-urlencoded"])
async def test_oversized_chunked_body_413_not_fully_read(make_client, limit_1mb, content_type):
    c, sent = make_client(authenticate=False), []
    headers, body, _ = _multipart(10 * MIB, sent)
    if content_type:
        headers["Content-Type"] = content_type
    r = await c.post("/asset", content=body, headers=headers)
    assert r.status_code == 413 and "detail" in r.json()
    assert sum(sent) < 3 * MIB


async def test_body_below_cap_reaches_auth(make_client, limit_1mb):
    c, sent = make_client(authenticate=False), []
    headers, body, total = _multipart(MIB, sent)  # file at the limit: multipart overhead must not trip the cap
    r = await c.post("/asset", content=body, headers=headers)
    assert r.status_code == 401 and sum(sent) == total


async def test_schedule_preview_broker_down_does_not_fail_upload(manager_c, monkeypatch):
    from depot_server.worker import app

    def broker_down(*args, **kwargs):
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(app, "send_task", broker_down)
    r = await upload(manager_c, data=PNG, name="b.png")
    assert r.status_code == 201
    assert r.json()["preview_status"] == "pending"


async def test_preview_endpoint_404_while_pending(manager_c):
    a = (await upload(manager_c, data=PNG, name="b.png")).json()
    assert (await manager_c.get(f"/asset/{a['id']}/preview")).status_code == 404


async def test_preview_endpoint_serves_ready(manager_c, seeded):
    from depot_server.db2.models.asset.enums import PreviewStatus
    from depot_server.db2.repository.asset.repo_asset import AssetRepo

    a = (await upload(manager_c, data=PNG, name="b.png")).json()
    sha = a["sha256"]
    uri = f"file://{a['id']}/preview-{sha}.webp"
    assert await AssetRepo.set_preview_if_hash(a["id"], sha, PreviewStatus.READY, uri)
    target = Path(seeded.storage_path) / a["id"] / f"preview-{sha}.webp"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(WEBP)

    r = await manager_c.get(f"/asset/{a['id']}/preview")
    assert r.status_code == 200 and r.content == WEBP
    assert r.headers["content-type"] == "image/webp"
    assert r.headers["etag"] == f'"{sha}-preview"' and "immutable" not in r.headers["cache-control"]
    r304 = await manager_c.get(f"/asset/{a['id']}/preview", headers={"If-None-Match": f'"{sha}-preview"'})
    assert r304.status_code == 304
    rv = await manager_c.get(f"/asset/{a['id']}/preview?v={sha}")
    assert "immutable" in rv.headers["cache-control"]


async def test_preview_endpoint_respects_visibility(manager_c, member_c, seeded):
    from depot_server.db2.models.asset.enums import PreviewStatus
    from depot_server.db2.repository.asset.repo_asset import AssetRepo

    a = (await upload(manager_c, data=PNG, name="b.png", visibility="internal")).json()
    sha = a["sha256"]
    assert await AssetRepo.set_preview_if_hash(a["id"], sha, PreviewStatus.READY,
                                               f"file://{a['id']}/preview-{sha}.webp")
    target = Path(seeded.storage_path) / a["id"] / f"preview-{sha}.webp"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(WEBP)

    assert (await manager_c.get(f"/asset/{a['id']}/preview")).status_code == 200
    assert (await member_c.get(f"/asset/{a['id']}/preview")).status_code == 404
