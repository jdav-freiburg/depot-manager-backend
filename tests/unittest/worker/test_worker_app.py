from datetime import datetime
from pathlib import Path

import pytest

from depot_server.config.config import AssetsConfig
from depot_server.logic.assets.storage import LocalStorage
from depot_server.worker import app, asset_tasks


def test_tasks_registered() -> None:
    assert {"asset.sweep_unreferenced", "asset.purge_bin"} <= set(app.tasks)


def test_app_settings() -> None:
    assert app.conf.task_acks_late is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.timezone == "UTC"


def test_beat_schedule() -> None:
    s = app.conf.beat_schedule
    assert s["asset.sweep_unreferenced"]["schedule"] == 3600
    assert s["asset.sweep_unreferenced"]["task"] == "asset.sweep_unreferenced"
    assert s["asset.purge_bin"]["task"] == "asset.purge_bin"
    purge = s["asset.purge_bin"]["schedule"]
    assert purge.hour == {3} and purge.minute == {0}


def test_sweep_task_calls_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[AssetsConfig] = []

    async def fake(cfg: AssetsConfig, now: datetime | None = None) -> int:
        calls.append(cfg)
        return 7

    monkeypatch.setattr(asset_tasks.runtime, "run", lambda f: __import__("asyncio").run(f()))
    monkeypatch.setattr(asset_tasks.lifecycle, "sweep_unreferenced", fake)
    assert asset_tasks.sweep_unreferenced.apply().get() == 7
    assert len(calls) == 1


def test_purge_task_calls_lifecycle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[LocalStorage, AssetsConfig]] = []

    async def fake(storage: LocalStorage, cfg: AssetsConfig, now: datetime | None = None) -> int:
        calls.append((storage, cfg))
        return 2

    monkeypatch.setattr(asset_tasks.config.assets, "storage_path", str(tmp_path))
    monkeypatch.setattr(asset_tasks.runtime, "run", lambda f: __import__("asyncio").run(f()))
    monkeypatch.setattr(asset_tasks.lifecycle, "purge_bin", fake)
    assert asset_tasks.purge_bin.apply().get() == 2
    assert len(calls) == 1
