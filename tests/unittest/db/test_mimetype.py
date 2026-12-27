import pytest

from depot_server.db2.repository.asset.repo_mimetype import MimeTypeRepo

pytestmark = pytest.mark.asyncio


async def test_get_by_mime_returns_matching_row(tortoise_db: None) -> None:
    await MimeTypeRepo.create(mime="application/pdf", description="PDF", preview=True)
    await MimeTypeRepo.create(mime="image/png", description="PNG")

    pdf = await MimeTypeRepo.get_by_mime("application/pdf")
    png = await MimeTypeRepo.get_by_mime("image/png")

    assert pdf is not None and (pdf.description, pdf.preview) == ("PDF", True)
    assert png is not None and png.preview is False  # default


async def test_get_by_mime_unknown_is_none(tortoise_db: None) -> None:
    await MimeTypeRepo.create(mime="application/pdf", description="PDF")

    assert await MimeTypeRepo.get_by_mime("application/zip") is None
    assert await MimeTypeRepo.get_by_mime("") is None
