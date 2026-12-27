import re
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import FileResponse, RedirectResponse, Response

from depot_server.logic.assets.convert import AssetDelivery
from depot_server.logic.assets.errors import AssetNotFound
from depot_server.logic.assets.sniff import is_external
from depot_server.logic.assets.storage import LocalStorage

from .models.asset import PreviewStatus

_IMMUTABLE = "private, max-age=31536000, immutable"
_REVALIDATE = "private, no-cache"
_UNSAFE = re.compile(r'[/\\"\x00-\x1f\x7f]')


def content_disposition(filename: str | None, download: bool) -> str:
    disposition = "attachment" if download else "inline"
    if not filename:
        return disposition
    clean = _UNSAFE.sub("_", filename)
    fallback = "".join(c if c.isascii() else "_" for c in clean)
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(clean, safe='')}"


def cache_control(requested_version: str | None, current_hash: str) -> str:
    if requested_version is not None and requested_version == current_hash:
        return _IMMUTABLE
    return _REVALIDATE


def etag_matches(if_none_match: str | None, sha256: str) -> bool:
    """True if the If-None-Match header matches the ETag `"<sha256>"` (weak comparison)."""
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    wanted = f'"{sha256}"'
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == wanted:
            return True
    return False


def asset_response(request: Request, asset: AssetDelivery, storage: LocalStorage, download: bool,
                   version: str | None) -> Response:
    if is_external(asset.uri):
        return RedirectResponse(asset.uri, status_code=302)
    try:
        path = storage.path_for(asset.uri)
    except ValueError as e:
        raise AssetNotFound(str(asset.id)) from e
    if not path.is_file():
        raise AssetNotFound(str(asset.id))

    sha256 = asset.hash_
    if sha256 is None:  # only external assets lack a hash, and those never reach this point
        raise AssetNotFound(str(asset.id))
    headers = {
        "ETag": f'"{sha256}"',
        "Cache-Control": cache_control(version, sha256),
    }
    if etag_matches(request.headers.get("if-none-match"), sha256):
        return Response(status_code=304, headers=headers)
    headers["Content-Disposition"] = content_disposition(asset.original_filename, download)
    headers["X-Content-Type-Options"] = "nosniff"
    return FileResponse(path, media_type=asset.mime_id, headers=headers)


def preview_response(request: Request, asset: AssetDelivery, storage: LocalStorage, version: str | None) -> Response:
    if asset.preview_status != PreviewStatus.READY or asset.preview_uri is None:
        raise AssetNotFound(str(asset.id))
    try:
        path = storage.path_for(asset.preview_uri)
    except ValueError as e:
        raise AssetNotFound(str(asset.id)) from e
    if not path.is_file():
        raise AssetNotFound(str(asset.id))

    sha256 = asset.hash_
    if sha256 is None:  # only external assets lack a hash, and those never reach this point
        raise AssetNotFound(str(asset.id))
    etag = f'"{sha256}-preview"'
    headers = {"ETag": etag, "Cache-Control": cache_control(version, sha256)}
    # etag_matches compares against '"<value>"', so the preview tag is passed as the value.
    if etag_matches(request.headers.get("if-none-match"), f"{sha256}-preview"):
        return Response(status_code=304, headers=headers)
    headers["X-Content-Type-Options"] = "nosniff"
    return FileResponse(path, media_type="image/webp", headers=headers)
