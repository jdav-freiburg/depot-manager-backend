import contextlib
import logging
from uuid import uuid4

import pytest

from depot_server.logic.assets import preview_hook

pytestmark = pytest.mark.asyncio


async def test_schedule_preview_sends_task_with_bounded_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from depot_server.worker import app

    conn_kwargs: list[dict] = []
    calls: list[tuple[str, dict]] = []

    def fake_conn(*args: object, **kw: object) -> contextlib.AbstractContextManager[str]:
        conn_kwargs.append(kw)
        return contextlib.nullcontext("conn")

    monkeypatch.setattr(app, "connection_for_write", fake_conn)
    monkeypatch.setattr(app, "send_task", lambda name, **kw: calls.append((name, kw)))
    asset_id, sha = uuid4(), "ab" * 32

    await preview_hook.schedule_preview(asset_id, sha)

    assert conn_kwargs == [{"transport_options": {"max_retries": 0, "socket_connect_timeout": 2}}]
    assert calls == [("asset.generate_preview",
                      {"args": [str(asset_id), sha], "connection": "conn", "retry": False})]


async def test_schedule_preview_runs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from depot_server.worker import app

    threads: list[int] = []
    monkeypatch.setattr(app, "send_task", lambda name, **kw: threads.append(threading.get_ident()))

    await preview_hook.schedule_preview(uuid4(), "ab" * 32)

    assert threads and threads[0] != threading.get_ident()


async def test_schedule_preview_broker_down_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch,
                                                                 caplog: pytest.LogCaptureFixture) -> None:
    from depot_server.worker import app

    def broker_down(name: str, **kw: object) -> None:
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(app, "send_task", broker_down)
    asset_id = uuid4()

    with caplog.at_level(logging.ERROR):
        await preview_hook.schedule_preview(asset_id, "cd" * 32)

    assert str(asset_id) in caplog.text
