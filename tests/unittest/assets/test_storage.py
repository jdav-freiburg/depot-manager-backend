from collections.abc import AsyncIterator, Iterable
import hashlib
from pathlib import Path
from uuid import uuid4

import pytest

from depot_server.logic.assets.errors import FileTooLarge
from depot_server.logic.assets.storage import LocalStorage


async def chunks(parts: Iterable[bytes]) -> AsyncIterator[bytes]:
    for p in parts:
        yield p


@pytest.mark.asyncio
async def test_write_temp_hashes_and_counts(tmp_path: Path) -> None:
    t = await LocalStorage(tmp_path).write_temp(chunks([b"ab", b"cd"]), max_bytes=10)
    assert t.sha256 == hashlib.sha256(b"abcd").hexdigest() and t.size == 4
    assert t.path.read_bytes() == b"abcd"


@pytest.mark.asyncio
async def test_write_temp_over_limit_cleans_up(tmp_path: Path) -> None:
    with pytest.raises(FileTooLarge):
        await LocalStorage(tmp_path).write_temp(chunks([b"x" * 6, b"x" * 6]), max_bytes=10)
    assert list((tmp_path / ".tmp").iterdir()) == []


@pytest.mark.asyncio
async def test_write_temp_exception_cleans_up(tmp_path: Path) -> None:
    async def broken() -> AsyncIterator[bytes]:
        yield b"abc"
        raise RuntimeError("aborted")

    with pytest.raises(RuntimeError):
        await LocalStorage(tmp_path).write_temp(broken(), max_bytes=10)
    assert list((tmp_path / ".tmp").iterdir()) == []


@pytest.mark.asyncio
async def test_commit_moves_into_asset_dir(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    t = await storage.write_temp(chunks([b"data"]), max_bytes=10)
    asset_id = uuid4()
    uri = storage.commit(t, asset_id)
    assert uri == f"file://{asset_id}/{t.sha256}"
    assert storage.path_for(uri).read_bytes() == b"data"
    assert not t.path.exists()


@pytest.mark.asyncio
async def test_delete_and_discard(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    t = await storage.write_temp(chunks([b"data"]), max_bytes=10)
    storage.discard(t)
    storage.discard(t)
    assert not t.path.exists()
    t = await storage.write_temp(chunks([b"data"]), max_bytes=10)
    uri = storage.commit(t, uuid4())
    storage.delete(uri)
    storage.delete(uri)
    assert not storage.path_for(uri).exists()


def test_path_for_rejects_traversal(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    with pytest.raises(ValueError):
        storage.path_for("file://../etc/passwd")
    with pytest.raises(ValueError):
        storage.path_for("https://example.com/x")


def test_delete_asset_dir(tmp_path: Path) -> None:
    storage, asset_id, other = LocalStorage(tmp_path / "root"), uuid4(), uuid4()
    for i in (asset_id, other):
        (storage.root / str(i) / "sub").mkdir(parents=True)
        (storage.root / str(i) / "f").write_bytes(b"x")
    storage.delete_asset(asset_id)
    storage.delete_asset(asset_id)  # already gone: no error
    assert not (storage.root / str(asset_id)).exists() and (storage.root / str(other) / "f").exists()


def test_delete_asset_dir_stays_in_root(tmp_path: Path) -> None:
    storage, asset_id = LocalStorage(tmp_path / "root"), uuid4()
    outside, neighbour = tmp_path / "outside", tmp_path / "root" / "neighbour"
    storage.root.mkdir()
    for target in (outside, neighbour):
        target.mkdir(parents=True)
        (target / "f").write_bytes(b"x")
        link = storage.root / str(asset_id)
        link.symlink_to(target)
        with pytest.raises((ValueError, OSError)):
            storage.delete_asset(asset_id)
        link.unlink()
        assert (target / "f").exists()
    for bad in ("", ".", "..", "../outside"):
        with pytest.raises(ValueError):
            storage.delete_asset(bad)  # type: ignore[arg-type]
    assert (outside / "f").exists()
