from collections.abc import AsyncIterator
import io
from pathlib import Path
from uuid import UUID
from uuid import uuid4

from PIL import Image
import pytest

from depot_server.auth import CurrentUser
from depot_server.config.config import AssetsConfig
from depot_server.db2.models import Asset
from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.db2.repository.asset.repo_asset import AssetRepo
from depot_server.logic.assets.preview import generate_preview
from depot_server.logic.assets.service import AssetService
from depot_server.logic.assets.storage import LocalStorage

pytestmark = pytest.mark.asyncio

PDF = b"%PDF-1.4\nhello\n%%EOF"


def image_bytes(size: tuple[int, int] = (1000, 500), color: str = "red", fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


async def chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def up(service: AssetService, user: CurrentUser, data: bytes, name: str = "a.png") -> Asset:
    return (await service.upload(user, chunks(data), name, "gal", None, None, None)).asset


@pytest.fixture
def storage(assets_cfg: AssetsConfig) -> LocalStorage:
    return LocalStorage(assets_cfg.storage_path)


async def test_preview_png_ready(service: AssetService, manager: CurrentUser, storage: LocalStorage) -> None:
    asset = await up(service, manager, image_bytes())
    assert asset.preview_status == PreviewStatus.PENDING
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.READY
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.READY
    assert fresh.preview_uri == f"file://{asset.id}/preview-{asset.hash_}.webp"
    path = storage.path_for(fresh.preview_uri)
    with Image.open(path) as img:
        assert img.format == "WEBP"
        assert img.size == (400, 200)


async def test_preview_pdf_none(service: AssetService, manager: CurrentUser, storage: LocalStorage) -> None:
    asset = await up(service, manager, PDF, "a.pdf")
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.NONE
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.NONE and fresh.preview_uri is None


async def test_preview_corrupt_image_fails_cleanly(
        service: AssetService, manager: CurrentUser, storage: LocalStorage) -> None:
    asset = await up(service, manager, b"\x89PNG\r\n\x1a\n" + b"garbage" * 20)
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.FAILED
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.FAILED and fresh.preview_uri is None
    assert not list(storage.root.glob(f"{asset.id}/preview-*"))


async def test_preview_ignores_stale_hash(service: AssetService, manager: CurrentUser, storage: LocalStorage) -> None:
    asset = await up(service, manager, image_bytes(color="red"))
    old_hash = asset.hash_
    await service.replace_file(manager, asset.id, chunks(image_bytes(color="blue")), "b.png")
    new_hash = (await AssetRepo.get_live(asset.id)).hash_
    assert new_hash != old_hash
    result = await generate_preview(storage, asset.id, old_hash)
    assert result == PreviewStatus.PENDING
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.PENDING and fresh.preview_uri is None
    assert not list(storage.root.glob(f"{asset.id}/preview-*"))


async def test_preview_for_missing_asset_is_noop(storage: LocalStorage, seeded: AssetsConfig) -> None:
    assert await generate_preview(storage, uuid4(), "0" * 64) == PreviewStatus.NONE


async def test_preview_replaces_old_preview_file(
        service: AssetService, manager: CurrentUser, storage: LocalStorage) -> None:
    asset = await up(service, manager, image_bytes(color="red"))
    await generate_preview(storage, asset.id, asset.hash_)
    await service.replace_file(manager, asset.id, chunks(image_bytes(color="blue")), "b.png")
    new_hash = (await AssetRepo.get_live(asset.id)).hash_
    assert await generate_preview(storage, asset.id, new_hash) == PreviewStatus.READY
    previews = sorted(p.name for p in storage.root.glob(f"{asset.id}/preview-*"))
    assert previews == [f"preview-{new_hash}.webp"]


async def test_preview_corrupt_body_with_valid_header_fails_cleanly(service: AssetService, manager: CurrentUser,
                                                                    storage: LocalStorage) -> None:
    data = bytearray(image_bytes(size=(200, 200)))
    data[40:60] = b"\x00" * 20  # corrupt the start of the IDAT payload
    asset = await up(service, manager, bytes(data))
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.FAILED
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.FAILED and fresh.preview_uri is None


async def test_preview_cleanup_keeps_newer_hash_preview(service: AssetService, manager: CurrentUser,
                                                        storage: LocalStorage, monkeypatch: pytest.MonkeyPatch) -> None:
    asset = await up(service, manager, image_bytes(color="red"))
    h1 = asset.hash_
    original = AssetRepo.set_preview_if_hash
    state = {"nested": False, "h2": None}

    async def racing(asset_id: UUID, sha256: str, status: PreviewStatus, uri: str | None) -> bool:
        ok = await original(asset_id, sha256, status, uri)
        if not state["nested"]:
            state["nested"] = True
            await service.replace_file(manager, asset_id, chunks(image_bytes(color="blue")), "b.png")
            state["h2"] = (await AssetRepo.get_live(asset_id)).hash_
            await generate_preview(storage, asset_id, state["h2"])
        return ok

    monkeypatch.setattr(AssetRepo, "set_preview_if_hash", racing)
    await generate_preview(storage, asset.id, h1)
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.READY
    assert fresh.preview_uri == f"file://{asset.id}/preview-{state['h2']}.webp"
    assert storage.path_for(fresh.preview_uri).exists()


async def test_preview_unexpected_pillow_error_fails_cleanly(
        service: AssetService, manager: CurrentUser, storage: LocalStorage, monkeypatch: pytest.MonkeyPatch) -> None:
    from depot_server.logic.assets import preview

    def broken(source: Path, target: Path) -> None:
        raise SyntaxError("broken PNG file")  # what Pillow raises on a bad chunk CRC; not an OSError

    monkeypatch.setattr(preview, "_render", broken)
    asset = await up(service, manager, image_bytes())
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.FAILED
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.FAILED and fresh.preview_uri is None
    assert not list(storage.root.glob(f"{asset.id}/preview-*"))


async def test_preview_bomb_warning_range_fails(service: AssetService, manager: CurrentUser, storage: LocalStorage,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    asset = await up(service, manager, image_bytes((100, 100)))  # 10000 px
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 8000)  # 1x < 10000 <= 2x: Pillow only warns
    assert await generate_preview(storage, asset.id, asset.hash_) == PreviewStatus.FAILED
    fresh = await AssetRepo.get_live(asset.id)
    assert fresh.preview_status == PreviewStatus.FAILED and fresh.preview_uri is None
