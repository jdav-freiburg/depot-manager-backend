import asyncio
import hashlib
import os
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from depot_server.logic.assets.errors import FileTooLarge

_FILE_SCHEME = "file://"


@dataclass(frozen=True)
class TempFile:
    path: Path
    sha256: str
    size: int


class LocalStorage:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    @property
    def _tmp_dir(self) -> Path:
        return self.root / ".tmp"

    async def write_temp(self, chunks: AsyncIterator[bytes], max_bytes: int) -> TempFile:
        """Stream chunks to a temp file, hashing and counting. Cleans up on any failure."""
        self._tmp_dir.mkdir(parents=True, exist_ok=True)
        path = self._tmp_dir / str(uuid4())
        digest = hashlib.sha256()
        size = 0
        try:
            with open(path, "wb") as f:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLarge(f"upload exceeds {max_bytes} bytes")
                    digest.update(chunk)
                    await asyncio.to_thread(f.write, chunk)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return TempFile(path=path, sha256=digest.hexdigest(), size=size)

    def commit(self, temp: TempFile, asset_id: UUID) -> str:
        target = self.root / str(asset_id) / temp.sha256
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temp.path, target)
        return f"{_FILE_SCHEME}{asset_id}/{temp.sha256}"

    def path_for(self, uri: str) -> Path:
        if not uri.startswith(_FILE_SCHEME):
            raise ValueError(f"not a local uri: {uri}")
        root = self.root.resolve()
        path = (root / uri[len(_FILE_SCHEME):]).resolve()
        if not path.is_relative_to(root) or path == root:
            raise ValueError(f"uri escapes storage root: {uri}")
        return path

    def delete(self, uri: str) -> None:
        path = self.path_for(uri)
        path.unlink(missing_ok=True)
        try:
            path.parent.rmdir()  # drop empty asset dir
        except OSError:
            pass

    def delete_asset(self, asset_id: UUID) -> None:
        """Remove the whole asset directory (files, previews, leftovers). Never follows a symlinked directory."""
        root = self.root.resolve()
        path = root / str(asset_id)
        if not str(asset_id) or path.parent != root or path.name in (".", "..", ".tmp"):
            raise ValueError(f"not an asset directory: {asset_id!r}")
        if not path.exists(follow_symlinks=False):
            return
        if path.is_symlink():
            raise ValueError(f"asset directory is a symlink: {path}")
        shutil.rmtree(path)

    def discard(self, temp: TempFile) -> None:
        temp.path.unlink(missing_ok=True)
