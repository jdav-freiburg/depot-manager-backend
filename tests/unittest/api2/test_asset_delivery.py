from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
import pytest

from depot_server.api2.asset_delivery import (
    asset_response,
    cache_control,
    content_disposition,
    etag_matches,
    preview_response,
)
from depot_server.api2.models.asset import PreviewStatus
from depot_server.logic.assets.convert import AssetDelivery
from depot_server.logic.assets.errors import AssetNotFound
from depot_server.logic.assets.storage import LocalStorage

SHA = "a" * 64
CONTENT = b"0123456789abcdef"
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "


def test_content_disposition_unicode_and_quotes() -> None:
    h = content_disposition('Gebrauchsanleitung „Gurt" / v2.pdf', download=True)
    h.encode("latin-1")  # must not raise
    assert h.startswith("attachment;") and "filename*=UTF-8''" in h and "/" not in h.split("filename*")[0]
    assert '"' not in h.split("filename=")[1].split(";")[0].strip('"')
    assert "%E2%80%9E" in h  # „ percent-encoded


def test_content_disposition_inline_and_no_filename() -> None:
    assert content_disposition("a.pdf", download=False).startswith("inline;")
    assert content_disposition(None, download=False) == "inline"
    assert content_disposition(None, download=True) == "attachment"


def test_content_disposition_strips_separators_and_backslashes() -> None:
    h = content_disposition("..\\..\\etc/passwd", download=False)
    assert "\\" not in h and "/" not in h


def test_cache_control_versioned_vs_plain() -> None:
    assert cache_control(SHA, SHA) == "private, max-age=31536000, immutable"
    assert cache_control(None, SHA) == "private, no-cache"
    assert cache_control("b" * 64, SHA) == "private, no-cache"


@pytest.mark.parametrize(
    "header,expected",
    [
        ('"abc"', True),
        ('W/"abc"', True),
        ('"x", "abc"', True),
        ('"x", W/"abc"', True),
        ("*", True),
        ('"x"', False),
        ('"abcd"', False),
        (None, False),
        ("", False),
    ],
)
def test_etag_matches_variants(header: str | None, expected: bool) -> None:
    assert etag_matches(header, "abc") is expected


def _asset(uri: str, mime: str | None = "application/pdf", hash_: str | None = SHA,
           filename: str | None = "doc.pdf", preview_uri: str | None = None,
           preview_status: PreviewStatus = PreviewStatus.NONE) -> AssetDelivery:
    return AssetDelivery(id=uuid4(), uri=uri, mime_id=mime, hash_=hash_, original_filename=filename,
                         preview_uri=preview_uri, preview_status=preview_status)


def _client(asset: AssetDelivery, storage: LocalStorage, download: bool = False, version: str | None = None,
            preview: bool = False) -> TestClient:
    app = FastAPI()

    @app.get("/a")
    def get(request: Request) -> Response:
        if preview:
            return preview_response(request, asset, storage, version)
        return asset_response(request, asset, storage, download, version)

    return TestClient(app, follow_redirects=False)


@pytest.fixture
def stored(tmp_path: Path) -> tuple[LocalStorage, AssetDelivery]:
    asset_id = uuid4()
    d = tmp_path / str(asset_id)
    d.mkdir()
    (d / SHA).write_bytes(CONTENT)
    return LocalStorage(tmp_path), _asset(f"file://{asset_id}/{SHA}")


def test_asset_response_200_headers(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage).get("/a")
    assert r.status_code == 200
    assert r.content == CONTENT
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["etag"] == f'"{SHA}"'
    assert r.headers["cache-control"] == "private, no-cache"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("inline;")


def test_asset_response_versioned_and_download(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage, download=True, version=SHA).get("/a")
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert r.headers["content-disposition"].startswith("attachment;")


def test_asset_response_wrong_version_is_not_immutable(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage, version="b" * 64).get("/a")
    assert r.headers["cache-control"] == "private, no-cache"


def test_asset_response_304_and_headers(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage).get("/a", headers={"If-None-Match": f'"{SHA}"'})
    assert r.status_code == 304
    assert r.content == b""
    assert r.headers["etag"] == f'"{SHA}"'
    assert r.headers["cache-control"] == "private, no-cache"


def test_asset_response_other_etag_serves_content(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage).get("/a", headers={"If-None-Match": '"other"'})
    assert r.status_code == 200 and r.content == CONTENT


def test_asset_response_range(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    r = _client(asset, storage).get("/a", headers={"Range": "bytes=0-3"})
    assert r.status_code == 206
    assert r.content == CONTENT[:4]


def test_asset_response_external_redirect() -> None:
    asset = _asset("https://example.com/x.pdf", mime=None, hash_=None)
    r = _client(asset, LocalStorage("/nonexistent")).get("/a")
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/x.pdf"


def test_asset_response_missing_file(tmp_path: Path) -> None:
    asset = _asset(f"file://{uuid4()}/{SHA}")
    with pytest.raises(AssetNotFound):
        asset_response(None, asset, LocalStorage(tmp_path), False, None)  # type: ignore[arg-type]  # no request needed


def test_asset_response_uri_escaping_storage_is_not_found(tmp_path: Path) -> None:
    asset = _asset("file://../../etc/passwd")
    with pytest.raises(AssetNotFound):
        asset_response(None, asset, LocalStorage(tmp_path), False, None)  # type: ignore[arg-type]  # no request needed


def test_asset_response_without_hash_is_not_found(stored: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored
    asset.hash_ = None
    with pytest.raises(AssetNotFound):
        asset_response(None, asset, storage, False, None)  # type: ignore[arg-type]  # no request needed


# ---- preview_response ----

PREVIEW_ETAG = f'"{SHA}-preview"'


@pytest.fixture
def stored_preview(tmp_path: Path) -> tuple[LocalStorage, AssetDelivery]:
    asset_id = uuid4()
    d = tmp_path / str(asset_id)
    d.mkdir()
    (d / f"preview-{SHA}.webp").write_bytes(WEBP)
    asset = _asset(f"file://{asset_id}/{SHA}", preview_uri=f"file://{asset_id}/preview-{SHA}.webp",
                   preview_status=PreviewStatus.READY)
    return LocalStorage(tmp_path), asset


def test_preview_response_serves_webp_with_headers(stored_preview: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored_preview
    r = _client(asset, storage, preview=True).get("/a")
    assert r.status_code == 200 and r.content == WEBP
    assert r.headers["content-type"] == "image/webp"
    assert r.headers["etag"] == PREVIEW_ETAG
    assert r.headers["cache-control"] == "private, no-cache"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_preview_response_304(stored_preview: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored_preview
    r = _client(asset, storage, preview=True).get("/a", headers={"If-None-Match": PREVIEW_ETAG})
    assert r.status_code == 304 and r.content == b""
    assert r.headers["etag"] == PREVIEW_ETAG


def test_preview_response_file_etag_does_not_match_preview(stored_preview: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored_preview
    r = _client(asset, storage, preview=True).get("/a", headers={"If-None-Match": f'"{SHA}"'})
    assert r.status_code == 200


def test_preview_response_versioned_is_immutable(stored_preview: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored_preview
    r = _client(asset, storage, version=SHA, preview=True).get("/a")
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"


@pytest.mark.parametrize("status", [PreviewStatus.NONE, PreviewStatus.PENDING, PreviewStatus.FAILED])
def test_preview_response_not_ready_is_not_found(
        stored_preview: tuple[LocalStorage, AssetDelivery], status: PreviewStatus) -> None:
    storage, asset = stored_preview
    asset.preview_status = status
    with pytest.raises(AssetNotFound):
        preview_response(None, asset, storage, None)  # type: ignore[arg-type]  # no request needed


def test_preview_response_ready_without_uri_is_not_found(
        stored_preview: tuple[LocalStorage, AssetDelivery]) -> None:
    storage, asset = stored_preview
    asset.preview_uri = None
    with pytest.raises(AssetNotFound):
        preview_response(None, asset, storage, None)  # type: ignore[arg-type]  # no request needed


def test_preview_response_missing_file_is_not_found(tmp_path: Path) -> None:
    asset = _asset(f"file://{uuid4()}/{SHA}", preview_uri=f"file://{uuid4()}/preview.webp",
                   preview_status=PreviewStatus.READY)
    with pytest.raises(AssetNotFound):
        preview_response(None, asset, LocalStorage(tmp_path), None)  # type: ignore[arg-type]  # no request needed
