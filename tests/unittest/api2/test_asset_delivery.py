from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from depot_server.api2.asset_delivery import (
    asset_response,
    cache_control,
    content_disposition,
    etag_matches,
)
from depot_server.logic.assets.errors import AssetNotFound
from depot_server.logic.assets.storage import LocalStorage

SHA = "a" * 64
CONTENT = b"0123456789abcdef"


def test_content_disposition_unicode_and_quotes():
    h = content_disposition('Gebrauchsanleitung „Gurt" / v2.pdf', download=True)
    h.encode("latin-1")  # must not raise
    assert h.startswith("attachment;") and "filename*=UTF-8''" in h and "/" not in h.split("filename*")[0]
    assert '"' not in h.split("filename=")[1].split(";")[0].strip('"')
    assert "%E2%80%9E" in h  # „ percent-encoded


def test_content_disposition_inline_and_no_filename():
    assert content_disposition("a.pdf", download=False).startswith("inline;")
    assert content_disposition(None, download=False) == "inline"
    assert content_disposition(None, download=True) == "attachment"


def test_content_disposition_strips_separators_and_backslashes():
    h = content_disposition("..\\..\\etc/passwd", download=False)
    assert "\\" not in h and "/" not in h


def test_cache_control_versioned_vs_plain():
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
def test_etag_matches_variants(header, expected):
    assert etag_matches(header, "abc") is expected


def _asset(uri, mime="application/pdf", hash_=SHA, filename="doc.pdf"):
    return SimpleNamespace(id=uuid4(), uri=uri, mime_id=mime, hash_=hash_, original_filename=filename)


def _client(asset, storage, download=False, version=None):
    app = FastAPI()

    @app.get("/a")
    def get(request: Request):
        return asset_response(request, asset, storage, download, version)

    return TestClient(app, follow_redirects=False)


@pytest.fixture
def stored(tmp_path):
    asset_id = uuid4()
    d = tmp_path / str(asset_id)
    d.mkdir()
    (d / SHA).write_bytes(CONTENT)
    return LocalStorage(tmp_path), _asset(f"file://{asset_id}/{SHA}")


def test_asset_response_200_headers(stored):
    storage, asset = stored
    r = _client(asset, storage).get("/a")
    assert r.status_code == 200
    assert r.content == CONTENT
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["etag"] == f'"{SHA}"'
    assert r.headers["cache-control"] == "private, no-cache"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-disposition"].startswith("inline;")


def test_asset_response_versioned_and_download(stored):
    storage, asset = stored
    r = _client(asset, storage, download=True, version=SHA).get("/a")
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert r.headers["content-disposition"].startswith("attachment;")


def test_asset_response_304_and_headers(stored):
    storage, asset = stored
    r = _client(asset, storage).get("/a", headers={"If-None-Match": f'"{SHA}"'})
    assert r.status_code == 304
    assert r.content == b""
    assert r.headers["etag"] == f'"{SHA}"'
    assert r.headers["cache-control"] == "private, no-cache"


def test_asset_response_range(stored):
    storage, asset = stored
    r = _client(asset, storage).get("/a", headers={"Range": "bytes=0-3"})
    assert r.status_code == 206
    assert r.content == CONTENT[:4]


def test_asset_response_external_redirect():
    asset = _asset("https://example.com/x.pdf", mime=None, hash_=None)
    r = _client(asset, LocalStorage("/nonexistent")).get("/a")
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/x.pdf"


def test_asset_response_missing_file(tmp_path):
    asset = _asset(f"file://{uuid4()}/{SHA}")
    with pytest.raises(AssetNotFound):
        asset_response(None, asset, LocalStorage(tmp_path), False, None)  # type: ignore[arg-type]
