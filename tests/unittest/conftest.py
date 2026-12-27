from collections.abc import AsyncIterator
import contextlib

import pytest
import pytest_asyncio
from tortoise import Tortoise


@pytest_asyncio.fixture(scope="function")
async def tortoise_db() -> AsyncIterator[None]:
    await Tortoise.init(db_url="sqlite://:memory:", modules={"depot": ["depot_server.db2.models"]})
    await Tortoise.generate_schemas()
    yield
    await Tortoise.close_connections()


@pytest.fixture(autouse=True)
def no_broker(monkeypatch: pytest.MonkeyPatch) -> None:
    """No unit test talks to a real Celery broker: enqueueing is a no-op unless a test overrides it."""
    from depot_server.worker import app

    monkeypatch.setattr(app, "send_task", lambda *args, **kwargs: None)
    monkeypatch.setattr(app, "connection_for_write", lambda *args, **kwargs: contextlib.nullcontext())
