from collections.abc import Iterator
import logging
from pathlib import Path

import pytest
from tortoise.exceptions import DBConnectionError, OperationalError

from depot_server import api
from depot_server.auth.directory import InMemoryDirectory, set_user_directory
from depot_server.config import config
from depot_server.config.config import AssetsConfig
from depot_server.config.config import DbConfig

pytestmark = pytest.mark.asyncio


@pytest.fixture
def empty_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """App config pointing at an empty (unmigrated) sqlite database, without the mail cron."""
    async def noop() -> None:
        pass
    db = DbConfig(engine="sqlite", database=str(tmp_path / "empty.sqlite"))
    monkeypatch.setattr(api, "config", config.model_copy(update={"db": db}))
    monkeypatch.setattr(api, "mail_cron_startup", noop)
    monkeypatch.setattr(api, "mail_cron_shutdown", noop)
    set_user_directory(InMemoryDirectory())
    yield
    set_user_directory(None)


@pytest.mark.filterwarnings("ignore:Setting `add_exception_handlers`:DeprecationWarning")  # existing lifespan code
async def test_starts_on_unmigrated_db(empty_db: None, caplog: pytest.LogCaptureFixture) -> None:
    started = False
    with caplog.at_level(logging.ERROR, logger="Depot"):
        async with api.lifespan(api.app):
            started = True
    assert started
    [record] = [r for r in caplog.records if r.name == "Depot"]
    assert record.levelno == logging.ERROR and record.exc_info and "migrat" in record.getMessage()


@pytest.mark.parametrize("error", [OperationalError("x"), DBConnectionError("x"), ConnectionRefusedError("x")])
async def test_database_errors_are_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
                                          error: Exception) -> None:
    async def boom(_: AssetsConfig) -> None:
        raise error
    monkeypatch.setattr(api, "seed_asset_catalog", boom)
    with caplog.at_level(logging.ERROR, logger="Depot"):
        await api.seed_assets(config.assets)
    assert caplog.records


async def test_config_errors_still_fail_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(_: AssetsConfig) -> None:
        raise ValueError("bad visibility")
    monkeypatch.setattr(api, "seed_asset_catalog", boom)
    with pytest.raises(ValueError):
        await api.seed_assets(config.assets)
