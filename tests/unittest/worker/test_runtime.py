import asyncio
from pathlib import Path

import pytest
from tortoise import Tortoise

from depot_server.config import config
from depot_server.db2.models import Asset
from depot_server.worker import runtime


def _sqlite_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(config.db, "engine", "sqlite")
    monkeypatch.setattr(config.db, "database", str(tmp_path / "w.sqlite"))


async def _count() -> int:
    return await Asset.all().count()


def test_run_executes_coroutine_with_db_twice_in_same_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _sqlite_config(monkeypatch, tmp_path)

    async def schema_and_count() -> tuple[int, int]:
        await Tortoise.generate_schemas()
        return await _count(), id(asyncio.get_running_loop())

    n1, loop1 = runtime.run(schema_and_count)
    n2 = runtime.run(_count)
    n3, loop3 = runtime.run(lambda: _loop_id())
    assert (n1, n2) == (0, 0)
    assert loop1 == loop3  # one persistent loop, so connections stay valid


async def _loop_id() -> tuple[int, int]:
    return await _count(), id(asyncio.get_running_loop())


def test_reset_closes_loop_and_allows_restart(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _sqlite_config(monkeypatch, tmp_path)

    async def prep() -> int:
        await Tortoise.generate_schemas()
        return 1

    runtime.run(prep)
    loop = runtime._loop
    runtime._reset()
    assert loop.is_closed() and runtime._loop is None
    assert runtime.run(_count) == 0  # re-initialised from the sqlite file
