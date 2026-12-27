"""Asset upload / download against the real stack (file storage, DB, auth)."""
import hashlib

import asyncpg
import httpx
import pytest

from ..conftest import ApiAs

# Minimal content that is detected as application/pdf by its magic bytes.
PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
SHA = hashlib.sha256(PDF).hexdigest()


def _upload(client: httpx.Client, content: bytes = PDF, asset_type: str = "gal", filename: str = "a.pdf",
            **data: str) -> httpx.Response:
    return client.post(
        "/asset",
        files={"file": (filename, content, "application/pdf")},
        data={"asset_type": asset_type, **data},
    )


def _upload_id(client: httpx.Client, asset_type: str = "gal", **data: str) -> str:
    resp = _upload(client, asset_type=asset_type, **data)  # type: ignore[arg-type]  # data only holds form fields
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_upload_download_roundtrip(api: httpx.Client) -> None:
    resp = _upload(api)
    assert resp.status_code == 201, resp.text
    info = resp.json()
    assert info["sha256"] == SHA

    content = api.get(f"/asset/{info['id']}")
    assert content.status_code == 200, content.text
    assert content.content == PDF
    assert content.headers["etag"] == f'"{SHA}"'
    assert content.headers["x-content-type-options"] == "nosniff"


def test_conditional_get_304(api: httpx.Client) -> None:
    asset_id = _upload_id(api)
    resp = api.get(f"/asset/{asset_id}", headers={"If-None-Match": f'"{SHA}"'})
    assert resp.status_code == 304
    assert resp.content == b""


def test_dedup_returns_200_same_id(api: httpx.Client) -> None:
    first = _upload(api)
    second = _upload(api)
    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]


def test_internal_hidden_from_plain_user(api: httpx.Client, api_as: ApiAs) -> None:
    asset_id = _upload_id(api, asset_type="inspection_instruction", visibility="internal")
    assert api.get(f"/asset/{asset_id}/info").json()["visibility"] == "internal"

    plain = api_as(roles=[])
    assert plain.get(f"/asset/{asset_id}").status_code == 404
    assert plain.get(f"/asset/{asset_id}/info").status_code == 404


@pytest.mark.asyncio
async def test_row_persisted(api: httpx.Client, db: asyncpg.Connection) -> None:
    asset_id = _upload_id(api, asset_type="inspection_instruction")
    row = await db.fetchrow("SELECT visibility, size, hash_ FROM depot_asset WHERE id = $1", asset_id)
    assert row is not None
    assert row["visibility"] == "internal"  # default of the asset type
    assert row["size"] == len(PDF)
    assert row["hash_"] == SHA
