"""Task bodies of worker/asset_tasks.py: the async bridge, storage and logic are replaced by test doubles."""
import asyncio
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path
from typing import TypeVar
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from depot_server.db2.models.asset.enums import PreviewStatus
from depot_server.logic.assets.storage import LocalStorage
from depot_server.worker import asset_tasks

T = TypeVar("T")


@pytest.fixture
def bridge_calls(monkeypatch: pytest.MonkeyPatch) -> list[Callable[[], Awaitable[object]]]:
    """Replace the persistent-loop bridge by `asyncio.run`; collects the coroutine factories passed to it."""
    calls: list[Callable[[], Awaitable[object]]] = []

    def run(coro_factory: Callable[[], Awaitable[T]]) -> T:
        calls.append(coro_factory)

        async def _main() -> T:
            return await coro_factory()

        return asyncio.run(_main())

    monkeypatch.setattr(asset_tasks.runtime, "run", run)
    return calls


@pytest.fixture
def storage_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(asset_tasks.config.assets, "storage_path", str(tmp_path))
    return tmp_path


def test_sweep_unreferenced_runs_lifecycle_sweep_with_assets_config(
        monkeypatch: pytest.MonkeyPatch, bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    sweep = AsyncMock(return_value=7)
    monkeypatch.setattr(asset_tasks.lifecycle, "sweep_unreferenced", sweep)

    assert asset_tasks.sweep_unreferenced() == 7

    sweep.assert_awaited_once_with(asset_tasks.config.assets)
    assert len(bridge_calls) == 1  # one trip through the persistent loop


def test_sweep_unreferenced_logs_count(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
                                       bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.lifecycle, "sweep_unreferenced", AsyncMock(return_value=3))

    with caplog.at_level(logging.INFO, logger=asset_tasks.__name__):
        asset_tasks.sweep_unreferenced()

    assert "binned 3 asset(s)" in caplog.text


def test_sweep_unreferenced_propagates_failures(monkeypatch: pytest.MonkeyPatch,
                                                bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.lifecycle, "sweep_unreferenced", AsyncMock(side_effect=RuntimeError("db down")))

    with pytest.raises(RuntimeError, match="db down"):
        asset_tasks.sweep_unreferenced()


def test_purge_bin_runs_lifecycle_purge_with_local_storage(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    purge = AsyncMock(return_value=2)
    monkeypatch.setattr(asset_tasks.lifecycle, "purge_bin", purge)

    assert asset_tasks.purge_bin() == 2

    purge.assert_awaited_once()
    storage, cfg = purge.await_args.args  # type: ignore[union-attr]  # awaited once, asserted above
    assert isinstance(storage, LocalStorage) and storage.root == storage_root
    assert cfg is asset_tasks.config.assets
    assert len(bridge_calls) == 1


def test_purge_bin_logs_count_and_propagates_failures(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path, caplog: pytest.LogCaptureFixture,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.lifecycle, "purge_bin", AsyncMock(return_value=5))
    with caplog.at_level(logging.INFO, logger=asset_tasks.__name__):
        asset_tasks.purge_bin()
    assert "purged 5 asset(s)" in caplog.text

    monkeypatch.setattr(asset_tasks.lifecycle, "purge_bin", AsyncMock(side_effect=OSError("disk gone")))
    with pytest.raises(OSError, match="disk gone"):
        asset_tasks.purge_bin()


@pytest.mark.parametrize("status", list(PreviewStatus))
def test_generate_preview_returns_status_value(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path, status: PreviewStatus,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    generate = AsyncMock(return_value=status)
    monkeypatch.setattr(asset_tasks.preview, "generate_preview", generate)
    asset_id, sha = uuid4(), "ab" * 32

    assert asset_tasks.generate_preview(str(asset_id), sha) == status.value

    generate.assert_awaited_once()
    storage, called_id, called_sha = generate.await_args.args  # type: ignore[union-attr]  # asserted above
    assert isinstance(storage, LocalStorage) and storage.root == storage_root
    assert called_id == asset_id and called_sha == sha  # the id string is converted to a UUID
    assert len(bridge_calls) == 1


def test_generate_preview_logs_asset_and_status(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path, caplog: pytest.LogCaptureFixture,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.preview, "generate_preview", AsyncMock(return_value=PreviewStatus.READY))
    asset_id = uuid4()

    with caplog.at_level(logging.INFO, logger=asset_tasks.__name__):
        asset_tasks.generate_preview(str(asset_id), "cd" * 32)

    assert f"asset {asset_id} -> ready" in caplog.text


def test_generate_preview_propagates_failures(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.preview, "generate_preview", AsyncMock(side_effect=RuntimeError("boom")))

    with pytest.raises(RuntimeError, match="boom"):
        asset_tasks.generate_preview(str(uuid4()), "ab" * 32)


def test_generate_preview_rejects_malformed_asset_id(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    generate = AsyncMock(return_value=PreviewStatus.NONE)
    monkeypatch.setattr(asset_tasks.preview, "generate_preview", generate)

    with pytest.raises(ValueError):
        asset_tasks.generate_preview("not-a-uuid", "ab" * 32)

    generate.assert_not_called()


def test_tasks_are_registered_under_their_names() -> None:
    from depot_server.worker import app

    assert {"asset.sweep_unreferenced", "asset.purge_bin", "asset.generate_preview"} <= set(app.tasks)
    assert asset_tasks.generate_preview.name == "asset.generate_preview"


def test_task_apply_returns_value_through_celery(
        monkeypatch: pytest.MonkeyPatch, storage_root: Path,
        bridge_calls: list[Callable[[], Awaitable[object]]]) -> None:
    monkeypatch.setattr(asset_tasks.preview, "generate_preview", AsyncMock(return_value=PreviewStatus.FAILED))

    assert asset_tasks.generate_preview.apply(args=[str(uuid4()), "ab" * 32]).get() == "failed"
