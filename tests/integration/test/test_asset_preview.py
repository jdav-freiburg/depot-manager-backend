"""Thumbnail generation by the Celery worker against the real stack."""
import io
import time

import httpx
from PIL import Image


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_image_upload_gets_preview(api: httpx.Client) -> None:
    resp = api.post(
        "/asset",
        files={"file": ("pic.png", _png(), "image/png")},
        data={"asset_type": "gal"},
    )
    assert resp.status_code == 201, resp.text
    asset_id = resp.json()["id"]

    deadline = time.monotonic() + 30
    status = None
    while time.monotonic() < deadline:
        status = api.get(f"/asset/{asset_id}/info").json()["preview_status"]
        if status in ("ready", "failed"):
            break
        time.sleep(0.5)
    assert status == "ready"

    preview = api.get(f"/asset/{asset_id}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"] == "image/webp"
    assert max(Image.open(io.BytesIO(preview.content)).size) <= 400
